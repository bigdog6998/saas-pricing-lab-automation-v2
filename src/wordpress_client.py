"""Fail-closed WordPress draft creation with remote duplicate verification."""
import base64
import json
import re
from html import unescape
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


ALLOWED_HOSTS = {"staging.saaspricinglab.com"}
EXPECTED_USERNAME = "saas_automation"
MAX_TITLE_LENGTH = 300
MAX_CONTENT_LENGTH = 100_000
MAX_RESPONSE_BYTES = 1_000_000


class _NoRedirectHandler(HTTPRedirectHandler):
    """Do not forward authenticated WordPress requests through redirects."""

    def redirect_request(self, request, fp, code, message, headers, new_url):
        return None


class WordPressError(RuntimeError):
    """Base class for safe WordPress integration errors."""


class WordPressTransportError(WordPressError):
    """A network or server failure with an uncertain request outcome."""


class WordPressResponseError(WordPressError):
    """A definite client-side HTTP rejection."""


class WordPressConflictError(WordPressError):
    """The topic marker exists remotely with conflicting content."""


class WordPressUncertainResult(WordPressError):
    """A create may have succeeded but could not be verified."""


def _default_transport(method, url, payload, headers, timeout):
    data = None if payload is None else json.dumps(
        payload, ensure_ascii=False
    ).encode("utf-8")
    request = Request(url, data=data, headers=headers, method=method)
    try:
        opener = build_opener(_NoRedirectHandler())
        with opener.open(request, timeout=timeout) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as error:
        if 300 <= error.code < 400:
            # A redirect response to a write request is not proof that the
            # server did not process it. Treat it as uncertain so callers
            # verify by read-only lookup and never blindly repeat the POST.
            raise WordPressTransportError(
                "WordPress redirected the request; its outcome may be uncertain."
            ) from error
        if error.code >= 500:
            raise WordPressTransportError(
                "WordPress returned a server error; the request outcome may be uncertain."
            ) from error
        raise WordPressResponseError(
            "WordPress rejected the request with an HTTP error."
        ) from error
    except (URLError, TimeoutError, OSError) as error:
        raise WordPressTransportError(
            "WordPress connection failed; sensitive connection details were withheld."
        ) from error

    if len(raw) > MAX_RESPONSE_BYTES:
        raise WordPressTransportError(
            "WordPress response exceeded the safe size limit; the request outcome may be uncertain."
        )
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise WordPressTransportError(
            "WordPress returned an unreadable response; the request outcome may be uncertain."
        ) from error


class WordPressDraftClient:
    """Create and verify WordPress drafts; never publish publicly."""

    def __init__(
        self, site_url, username, application_password,
        transport=None, timeout=15, media_transport=None,
    ):
        if not all(
            isinstance(value, str) and value.strip()
            for value in (site_url, username, application_password)
        ):
            raise ValueError("WordPress site URL and credentials are required.")
        if (
            not isinstance(timeout, (int, float))
            or isinstance(timeout, bool)
            or not 1 <= timeout <= 60
        ):
            raise ValueError("WordPress timeout must be between 1 and 60 seconds.")

        if username.strip() != EXPECTED_USERNAME:
            raise ValueError("WordPress credentials must use the dedicated saas_automation account.")
        parsed = urlsplit(site_url.strip())
        if (
            parsed.scheme != "https"
            or parsed.hostname not in ALLOWED_HOSTS
            or parsed.port not in (None, 443)
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("WordPress URL is not an approved HTTPS site URL.")

        self.api_root = urlunsplit((
            "https", parsed.netloc,
            parsed.path.rstrip("/") + "/wp-json/wp/v2", "", "",
        ))
        self.username = username.strip()
        self.application_password = application_password.strip()
        self.transport = transport or _default_transport
        self.media_transport = media_transport or self._default_media_transport
        self.timeout = timeout

    def verify_current_user(self):
        """Read-only authentication check for the configured WordPress account.

        This method performs exactly one GET request and never creates or
        modifies WordPress content.
        """
        query = urlencode({"context": "edit"})
        result = self._request(
            "GET", self.api_root + "/users/me?" + query
        )
        if not isinstance(result, dict):
            raise WordPressError("WordPress returned an invalid current-user response.")
        user_id = result.get("id")
        username = result.get("username")
        roles = result.get("roles")
        if (
            not isinstance(user_id, int)
            or isinstance(user_id, bool)
            or user_id <= 0
            or username != self.username
            or not isinstance(roles, list)
            or roles != ["saas_automation"]
        ):
            raise WordPressError(
                "The authenticated WordPress account did not match the expected SaaS Automation account."
            )
        return {
            "user_id": user_id,
            "username": username,
            "roles": roles,
            "read_only": True,
        }

    def update_page_seo_metadata(self, page_id, expected_title, seo_metadata):
        """Update only Yoast SEO metadata for one verified published staging page."""
        from .seo_metadata import validate_seo_metadata

        if (
            not isinstance(page_id, int) or isinstance(page_id, bool)
            or page_id <= 0
            or not isinstance(expected_title, str) or not expected_title.strip()
        ):
            raise ValueError("A positive page ID and exact expected page title are required.")
        metadata = validate_seo_metadata(seo_metadata)
        pages_root = self.api_root.rsplit("/posts", 1)[0] + "/pages"
        query = urlencode({
            "context": "edit",
            "_fields": "id,status,title,meta",
        })
        page_url = pages_root + "/" + str(page_id) + "?" + query
        expected_meta = {
            "_yoast_wpseo_title": metadata["title"],
            "_yoast_wpseo_metadesc": metadata["description"],
            "_yoast_wpseo_focuskw": metadata["focus_keyword"],
        }

        def read_and_verify():
            page = self._request("GET", page_url)
            if not isinstance(page, dict) or page.get("id") != page_id:
                raise WordPressError("WordPress returned an invalid page record.")
            title_value = page.get("title")
            title_raw = title_value.get("raw") if isinstance(title_value, dict) else title_value
            # WordPress may return an HTML-entity-encoded raw title. Decode
            # entities before the exact comparison; do not relax page identity.
            title_matches = (
                isinstance(title_raw, str)
                and unescape(title_raw) == expected_title
            )
            status_matches = page.get("status") == "publish"
            if not title_matches or not status_matches:
                raise WordPressConflictError(
                    "Staging page verification failed "
                    f"(page_id={page_id}, title_matches={title_matches}, "
                    f"status_matches={status_matches})."
                )
            page_meta = page.get("meta")
            return (
                isinstance(page_meta, dict)
                and all(page_meta.get(key) == value for key, value in expected_meta.items())
            )

        if read_and_verify():
            return {"page_id": page_id, "updated": False, "verified": True, "recovered": True}

        try:
            updated = self._request(
                "POST",
                pages_root + "/" + str(page_id),
                {"meta": expected_meta},
            )
        except WordPressTransportError as error:
            try:
                if read_and_verify():
                    return {"page_id": page_id, "updated": False, "verified": True, "recovered": True}
            except WordPressError as verify_error:
                raise WordPressUncertainResult(
                    "The page SEO update may have succeeded, but read-back verification failed."
                ) from verify_error
            raise WordPressUncertainResult(
                "The page SEO update outcome is uncertain; no second write was sent."
            ) from error

        if not isinstance(updated, dict) or updated.get("id") != page_id:
            raise WordPressUncertainResult(
                "WordPress did not confirm the expected page ID; no second write was sent."
            )
        if not read_and_verify():
            raise WordPressUncertainResult(
                "The page SEO metadata could not be verified exactly; no second write was sent."
            )
        return {"page_id": page_id, "updated": True, "verified": True, "recovered": False}

    @staticmethod
    def _validate_article(topic_id, title, content):
        if (
            not isinstance(topic_id, str)
            or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", topic_id)
        ):
            raise ValueError(
                "Topic ID must contain lowercase letters, numbers, and hyphens."
            )
        if (
            not isinstance(title, str)
            or not title.strip()
            or len(title) > MAX_TITLE_LENGTH
        ):
            raise ValueError("Article title is missing or too long.")
        if (
            not isinstance(content, str)
            or not content.strip()
            or len(content) > MAX_CONTENT_LENGTH
        ):
            raise ValueError("Article content is missing or too long.")
        return "spl-" + topic_id

    def _headers(self):
        token = base64.b64encode(
            (self.username + ":" + self.application_password).encode("utf-8")
        ).decode("ascii")
        return {
            "Authorization": "Basic " + token,
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "SaaS-Pricing-Lab-Automation/1.0",
        }

    def _request(self, method, url, payload=None):
        try:
            return self.transport(
                method, url, payload, self._headers(), self.timeout
            )
        except WordPressError:
            raise
        except Exception as error:
            # Do not expose provider exception text or request credentials.
            raise WordPressTransportError(
                "WordPress request failed; sensitive connection details were withheld."
            ) from error

    def _lookup(self, slug):
        # Include every readable post status. Restricting this lookup to
        # drafts can hide a published post with the same deterministic slug,
        # causing WordPress to create a suffixed duplicate on the next POST.
        query = urlencode({
            "slug": slug,
            "status": "any",
            "context": "edit",
            "_fields": "id,slug,status,title,content,excerpt,featured_media,meta",
        })
        result = self._request("GET", self.api_root + "/posts?" + query)
        if not isinstance(result, list):
            raise WordPressError("WordPress returned an invalid post lookup.")
        return result

    def _get_post_by_id(self, post_id):
        """Read one post directly by the ID returned from WordPress create."""
        query = urlencode({
            "context": "edit",
            "_fields": "id,slug,status,title,content,excerpt,featured_media,meta",
        })
        result = self._request(
            "GET", self.api_root + "/posts/" + str(post_id) + "?" + query
        )
        if not isinstance(result, dict):
            raise WordPressError("WordPress returned an invalid post-by-ID response.")
        return result

    @staticmethod
    def _matches(post, slug, title, content, excerpt=None, featured_media=None, seo_metadata=None):
        if not isinstance(post, dict):
            return False
        post_title = post.get("title")
        post_content = post.get("content")
        title_raw = (
            post_title.get("raw") if isinstance(post_title, dict) else post_title
        )
        content_raw = (
            post_content.get("raw")
            if isinstance(post_content, dict) else post_content
        )
        post_excerpt = post.get("excerpt")
        excerpt_raw = (
            post_excerpt.get("raw") if isinstance(post_excerpt, dict)
            else post_excerpt
        )
        # When the caller omits optional metadata, verify WordPress's
        # empty defaults rather than silently accepting unexpected values.
        excerpt_matches = (
            excerpt_raw in (None, "") if excerpt is None
            else excerpt_raw == excerpt
        )
        featured_media_value = post.get("featured_media")
        featured_media_matches = (
            featured_media_value in (None, 0) if featured_media is None
            else featured_media_value == featured_media
        )
        seo_matches = True
        if seo_metadata is not None:
            from .seo_metadata import validate_seo_metadata
            expected = validate_seo_metadata(seo_metadata)
            post_meta = post.get("meta")
            seo_matches = (
                isinstance(post_meta, dict)
                and post_meta.get("_yoast_wpseo_title") == expected["title"]
                and post_meta.get("_yoast_wpseo_metadesc") == expected["description"]
                and post_meta.get("_yoast_wpseo_focuskw") == expected["focus_keyword"]
            )
        return (
            excerpt_matches
            and featured_media_matches
            and seo_matches
            and post.get("slug") == slug
            and post.get("status") == "draft"
            and isinstance(post.get("id"), int)
            and not isinstance(post.get("id"), bool)
            and post["id"] > 0
            and title_raw == title
            and content_raw == content
        )

    def find_verified_draft(self, topic_id, title, content, excerpt=None, featured_media=None, seo_metadata=None):
        """Read-only lookup used to resolve previously ambiguous create attempts."""
        slug = self._validate_article(topic_id, title, content)
        existing = self._lookup(slug)
        if len(existing) > 1:
            raise WordPressConflictError(
                "Multiple WordPress posts use this topic marker."
            )
        if not existing:
            return None
        post = existing[0]
        if not self._matches(post, slug, title, content, excerpt, featured_media, seo_metadata):
            raise WordPressConflictError(
                "A WordPress post already uses this topic marker with different content."
            )
        return {
            "post_id": post["id"], "slug": slug,
            "status": post.get("status"), "recovered": True,
        }

    def _search_by_title(self, title):
        """Read-only WordPress search fallback for a draft with a changed slug."""
        query = urlencode({
            "search": title,
            "status": "draft",
            "context": "edit",
            "per_page": 20,
            "_fields": "id,slug,status,title,content,excerpt,featured_media",
        })
        result = self._request("GET", self.api_root + "/posts?" + query)
        if not isinstance(result, list):
            raise WordPressError("WordPress returned an invalid title search.")
        return result

    def inspect_draft(self, topic_id, title, content):
        """Read-only, sanitized diagnostics using both marker slug and exact title."""
        slug = self._validate_article(topic_id, title, content)
        posts = self._lookup(slug)
        lookup_method = "slug"
        if not posts:
            posts = [
                post for post in self._search_by_title(title)
                if isinstance(post, dict)
                and isinstance(post.get("title"), dict)
                and post["title"].get("raw") == title
            ]
            lookup_method = "exact_title_fallback"

        if len(posts) != 1:
            return {
                "count": len(posts),
                "lookup_method": lookup_method,
                "matches": False,
                "reason": "no matching marker or exact title" if not posts else "multiple exact-title records",
            }
        post = posts[0]
        post_title = post.get("title")
        post_content = post.get("content")
        title_raw = post_title.get("raw") if isinstance(post_title, dict) else post_title
        content_raw = post_content.get("raw") if isinstance(post_content, dict) else post_content
        return {
            "count": 1,
            "lookup_method": lookup_method,
            "post_id": post.get("id"),
            "actual_slug": post.get("slug") if isinstance(post.get("slug"), str) else None,
            "slug_matches": post.get("slug") == slug,
            "status": post.get("status"),
            "title_matches": title_raw == title,
            "content_matches": content_raw == content,
            "title_value_type": type(title_raw).__name__,
            "content_value_type": type(content_raw).__name__,
            "content_length": len(content_raw) if isinstance(content_raw, str) else None,
            "content_raw_available": isinstance(content_raw, str),
            "matches": self._matches(post, slug, title, content),
        }

    def inspect_post_by_id(self, post_id, expected_title):
        """Read-only lookup of one known post ID; never retrieves post content."""
        if (
            not isinstance(post_id, int)
            or isinstance(post_id, bool)
            or post_id <= 0
        ):
            raise ValueError("WordPress post ID must be a positive integer.")
        if not isinstance(expected_title, str) or not expected_title.strip():
            raise ValueError("Expected post title is required.")

        query = urlencode({
            "context": "edit",
            "_fields": "id,slug,status,title",
        })
        result = self._request(
            "GET", self.api_root + "/posts/" + str(post_id) + "?" + query
        )
        if not isinstance(result, dict):
            raise WordPressError("WordPress returned an invalid post-by-ID response.")

        title_value = result.get("title")
        title_raw = (
            title_value.get("raw") if isinstance(title_value, dict)
            else title_value
        )
        returned_id = result.get("id")
        return {
            "post_id": returned_id if isinstance(returned_id, int) else None,
            "id_matches": returned_id == post_id,
            "actual_slug": result.get("slug") if isinstance(result.get("slug"), str) else None,
            "status": result.get("status") if isinstance(result.get("status"), str) else None,
            "title_matches": title_raw == expected_title,
            "title_value_type": type(title_raw).__name__,
            "title_raw_available": isinstance(title_raw, str),
        }

    def inspect_post_content_by_id(self, post_id, expected_title, expected_content):
        """Read-only exact-content check by ID; returns flags, never content."""
        if not isinstance(post_id, int) or isinstance(post_id, bool) or post_id <= 0:
            raise ValueError("WordPress post ID must be a positive integer.")
        if not isinstance(expected_title, str) or not expected_title.strip():
            raise ValueError("Expected post title is required.")
        if not isinstance(expected_content, str) or not expected_content:
            raise ValueError("Expected post content is required.")
        query = urlencode({"context": "edit", "_fields": "id,slug,status,title,content"})
        result = self._request("GET", self.api_root + "/posts/" + str(post_id) + "?" + query)
        if not isinstance(result, dict):
            raise WordPressError("WordPress returned an invalid post-by-ID response.")
        title_value = result.get("title")
        content_value = result.get("content")
        title_raw = title_value.get("raw") if isinstance(title_value, dict) else title_value
        content_raw = content_value.get("raw") if isinstance(content_value, dict) else content_value
        returned_id = result.get("id")
        return {
            "post_id": returned_id if isinstance(returned_id, int) else None,
            "id_matches": returned_id == post_id,
            "actual_slug": result.get("slug") if isinstance(result.get("slug"), str) else None,
            "status": result.get("status") if isinstance(result.get("status"), str) else None,
            "title_matches": title_raw == expected_title,
            "content_matches": content_raw == expected_content,
            "content_raw_available": isinstance(content_raw, str),
            "content_length": len(content_raw) if isinstance(content_raw, str) else None,
        }


    @staticmethod
    def _default_media_transport(method, url, body, headers, timeout):
        request = Request(url, data=body, headers=headers, method=method)
        try:
            opener = build_opener(_NoRedirectHandler())
            with opener.open(request, timeout=timeout) as response:
                raw = response.read(MAX_RESPONSE_BYTES + 1)
        except HTTPError as error:
            if 300 <= error.code < 400:
                # A media POST may have been accepted before a redirect was
                # returned; callers must perform read-only recovery only.
                raise WordPressTransportError(
                    "WordPress redirected the media request; its outcome may be uncertain."
                ) from error
            if error.code >= 500:
                raise WordPressTransportError("WordPress media server error.") from error
            raise WordPressResponseError("WordPress rejected the media request.") from error
        except (URLError, TimeoutError, OSError) as error:
            raise WordPressTransportError("WordPress media connection failed.") from error
        if len(raw) > MAX_RESPONSE_BYTES:
            raise WordPressTransportError("WordPress media response exceeded the safe size limit.")
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise WordPressTransportError("WordPress media response was unreadable.") from error

    def find_verified_image(self, filename, image_bytes, alt_text, content_type=None):
        """Read-only recovery lookup; never creates media."""
        from .wordpress_media import prepare_image_upload

        prepared = prepare_image_upload(filename, image_bytes, alt_text, content_type)
        query = urlencode({
            "slug": prepared["slug"],
            "context": "edit",
            "_fields": "id,slug,media_type,mime_type,alt_text,source_url",
        })
        existing = self._request("GET", self.api_root + "/media?" + query)
        if not isinstance(existing, list):
            raise WordPressError("WordPress returned an invalid media lookup.")
        if len(existing) > 1:
            raise WordPressConflictError("Multiple media items use this image fingerprint.")
        if not existing:
            return None
        item = existing[0]
        if (
            not isinstance(item, dict)
            or item.get("slug") != prepared["slug"]
            or item.get("media_type") != "image"
            or item.get("mime_type") != prepared["mime_type"]
            or item.get("alt_text") != prepared["alt_text"]
            or not isinstance(item.get("id"), int)
            or isinstance(item.get("id"), bool)
            or item["id"] <= 0
        ):
            raise WordPressConflictError("An existing image fingerprint has conflicting metadata.")
        return {
            "media_id": item["id"], "slug": prepared["slug"],
            "source_url": item.get("source_url"), "recovered": True,
        }

    def upload_image(self, filename, image_bytes, alt_text, content_type=None):
        """Upload a validated image once and recover by its content fingerprint."""
        from .wordpress_media import prepare_image_upload

        prepared = prepare_image_upload(filename, image_bytes, alt_text, content_type)
        slug = prepared["slug"]
        query = urlencode({
            "slug": slug,
            "context": "edit",
            "_fields": "id,slug,media_type,mime_type,alt_text,source_url",
        })
        existing = self._request("GET", self.api_root + "/media?" + query)
        if not isinstance(existing, list):
            raise WordPressError("WordPress returned an invalid media lookup.")
        if len(existing) > 1:
            raise WordPressConflictError("Multiple media items use this image fingerprint.")
        if existing:
            item = existing[0]
            if not isinstance(item, dict):
                raise WordPressConflictError(
                    "An existing image fingerprint has a malformed media record."
                )
            if (
                item.get("slug") != slug
                or item.get("media_type") != "image"
                or item.get("mime_type") != prepared["mime_type"]
                or item.get("alt_text") != prepared["alt_text"]
                or not isinstance(item.get("id"), int)
                or isinstance(item.get("id"), bool)
                or item["id"] <= 0
            ):
                raise WordPressConflictError("An existing image fingerprint has conflicting metadata.")
            return {
                "media_id": item["id"], "slug": slug,
                "source_url": item.get("source_url"), "recovered": True,
            }

        headers = self._headers()
        headers.update(prepared["headers"])
        try:
            created = self.media_transport(
                "POST", self.api_root + "/media", prepared["body"], headers, self.timeout
            )
        except WordPressTransportError as error:
            try:
                recovered = self._request("GET", self.api_root + "/media?" + query)
            except WordPressError as verify_error:
                raise WordPressUncertainResult(
                    "Image upload may have succeeded, but verification failed; no second upload was sent."
                ) from verify_error
            if (
                isinstance(recovered, list) and len(recovered) == 1
                and isinstance(recovered[0], dict)
                and recovered[0].get("slug") == slug
                and recovered[0].get("media_type") == "image"
                and recovered[0].get("mime_type") == prepared["mime_type"]
                and recovered[0].get("alt_text") == prepared["alt_text"]
                and isinstance(recovered[0].get("id"), int)
                and not isinstance(recovered[0].get("id"), bool)
                and recovered[0]["id"] > 0
            ):
                item = recovered[0]
                return {
                    "media_id": item["id"], "slug": slug,
                    "source_url": item.get("source_url"), "recovered": True,
                }
            raise WordPressUncertainResult(
                "Image upload outcome is uncertain; no second upload was sent."
            ) from error

        if (
            not isinstance(created, dict)
            or not isinstance(created.get("id"), int)
            or isinstance(created.get("id"), bool)
            or created["id"] <= 0
        ):
            raise WordPressUncertainResult(
                "WordPress did not confirm a valid media ID; no second upload was sent."
            )
        verify_query = urlencode({
            "context": "edit",
            "_fields": "id,slug,media_type,mime_type,alt_text,source_url",
        })
        verified = self._request(
            "GET", self.api_root + "/media/" + str(created["id"]) + "?" + verify_query
        )
        if (
            not isinstance(verified, dict)
            or verified.get("id") != created["id"]
            or verified.get("slug") != slug
            or verified.get("media_type") != "image"
            or verified.get("mime_type") != prepared["mime_type"]
            or verified.get("alt_text") != prepared["alt_text"]
        ):
            raise WordPressUncertainResult(
                "Uploaded image could not be verified exactly; no second upload was sent."
            )
        return {
            "media_id": verified["id"], "slug": slug,
            "source_url": verified.get("source_url"), "recovered": False,
        }

    def create_draft(self, topic_id, title, content, excerpt=None, featured_media=None, seo_metadata=None):
        """Create a draft once, or recover an identical existing draft."""
        slug = self._validate_article(topic_id, title, content)
        if excerpt is not None and (
            not isinstance(excerpt, str) or len(excerpt) > 5000
        ):
            raise ValueError("WordPress excerpt must be text no longer than 5000 characters.")

        if featured_media is not None and (
            not isinstance(featured_media, int) or isinstance(featured_media, bool) or featured_media <= 0
        ):
            raise ValueError("Featured media ID must be a positive integer.")
        if seo_metadata is not None:
            from .seo_metadata import validate_seo_metadata
            seo_metadata = validate_seo_metadata(seo_metadata)
        existing = self.find_verified_draft(
            topic_id, title, content, excerpt, featured_media, seo_metadata
        )
        if existing is not None:
            return existing

        payload = {
            "title": title,
            "content": content,
            "slug": slug,
            "status": "draft",
        }
        if excerpt is not None:
            payload["excerpt"] = excerpt
        if featured_media is not None:
            payload["featured_media"] = featured_media
        if seo_metadata is not None:
            # Yoast SEO 29.0+ registers these fields for authenticated REST
            # writes on public post types. Exact read-back below is mandatory.
            payload["meta"] = {
                "_yoast_wpseo_title": seo_metadata["title"],
                "_yoast_wpseo_metadesc": seo_metadata["description"],
                "_yoast_wpseo_focuskw": seo_metadata["focus_keyword"],
            }
        try:
            created = self._request("POST", self.api_root + "/posts", payload)
        except WordPressTransportError as error:
            # Verify a possibly accepted POST; never blindly issue another POST.
            try:
                recovered = self._lookup(slug)
            except WordPressError as verify_error:
                raise WordPressUncertainResult(
                    "WordPress may have received the draft request, but verification failed. "
                    "No second create request was sent."
                ) from verify_error
            if (
                len(recovered) == 1
                and self._matches(recovered[0], slug, title, content, excerpt, featured_media, seo_metadata)
            ):
                post = recovered[0]
                return {
                    "post_id": post["id"], "slug": slug,
                    "status": post.get("status"), "recovered": True,
                }
            raise WordPressUncertainResult(
                "WordPress may have received the draft request, but no matching draft "
                "could be confirmed. No second create request was sent."
            ) from error

        if (
            not isinstance(created, dict)
            or not isinstance(created.get("id"), int)
            or isinstance(created.get("id"), bool)
            or created["id"] <= 0
        ):
            raise WordPressUncertainResult(
                "WordPress did not confirm a valid draft ID. "
                "No second create request was sent."
            )

        try:
            # Verify the exact resource identified by the POST response. Some
            # WordPress installations omit a newly created draft from collection
            # queries for Contributor accounts, even when the post is readable
            # directly by ID. A direct GET avoids treating that collection
            # filtering behavior as a failed create.
            post = self._get_post_by_id(created["id"])
        except WordPressError as error:
            raise WordPressUncertainResult(
                "WordPress returned a draft ID, but direct post verification failed. "
                "No second create request was sent."
            ) from error

        if (
            not self._matches(post, slug, title, content, excerpt, featured_media, seo_metadata)
            or post.get("id") != created["id"]
        ):
            raise WordPressUncertainResult(
                "The created draft could not be verified exactly by its returned ID. "
                "No second create request was sent."
            )
        return {
            "post_id": post["id"], "slug": slug,
            "status": post.get("status"), "recovered": False,
        }
