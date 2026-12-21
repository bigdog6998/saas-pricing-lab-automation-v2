"""Compressed, integrity-checked Dropbox backups for SaaS Pricing Lab.

This module is deliberately opt-in. It does not run unless the caller invokes it
with credentials supplied through the process environment. It never deletes
remote backups; retention cleanup requires a separately verified policy.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

MANIFEST_NAME = "backup-manifest.json"
REQUIRED_FILES = ("progress.json", "topics.json")
OPTIONAL_STATE_FILES = ("gemini_usage.json",)
MAX_ARCHIVE_BYTES = 100 * 1024 * 1024
MAX_UNPACKED_BYTES = 500 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 10_001  # Includes the manifest entry.
MAX_MANIFEST_BYTES = 4 * 1024 * 1024
MAX_API_RESPONSE_BYTES = 1024 * 1024
MAX_BACKUP_LIST_PAGES = 100
DROPBOX_API = "https://api.dropboxapi.com/2"
DROPBOX_CONTENT = "https://content.dropboxapi.com/2"


class BackupError(RuntimeError):
    """Safe, user-displayable backup failure without credential details."""


class DropboxNotFoundError(BackupError):
    """Dropbox confirmed that a requested folder path does not exist."""


def _reject_symlinked_path_components(path: str | Path, description: str) -> Path:
    """Reject a destination whose existing path components redirect through symlinks."""
    absolute = Path(os.path.abspath(os.fspath(path)))
    current = Path(absolute.anchor)
    for part in absolute.parts[1:]:
        current = current / part
        if current.is_symlink():
            raise BackupError(f"{description} must not contain a symbolic link.")
    return absolute


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Do not forward Dropbox authorization headers to redirect targets."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _dropbox_opener():
    return urllib.request.build_opener(_NoRedirectHandler())


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _validate_remote_backup_path(value: str) -> str:
    """Limit remote file access to one ZIP directly inside the snapshots folder."""
    if (
        not isinstance(value, str)
        or len(value) > 256
        or not value.startswith("/snapshots/")
        or value.count("/") != 2
        or "\\" in value
        or any(part in ("", ".", "..") for part in PurePosixPath(value).parts)
        or not re.fullmatch(r"/snapshots/[A-Za-z0-9][A-Za-z0-9._-]{0,120}\.zip", value)
    ):
        raise BackupError("Dropbox backup path must be a ZIP directly inside /snapshots.")
    return value


def _safe_relative(name: str) -> str:
    path = PurePosixPath(name)
    if (
        not name
        or path.is_absolute()
        or "\\" in name
        or any(part in ("", ".", "..") for part in path.parts)
        or name == MANIFEST_NAME
    ):
        raise BackupError("Backup contains an unsafe file path.")
    return path.as_posix()


def create_backup_archive(data_dir: str | Path, archive_path: str | Path) -> dict:
    """Create a consistent snapshot while progress writers are excluded."""
    requested_root = _reject_symlinked_path_components(
        data_dir, "Backup source directory"
    )
    if not requested_root.is_dir():
        raise BackupError("Backup source directory is unavailable.")

    # progress.json references immutable external content files. Hold the same
    # inter-process lock used by save_progress from inventory through hashing
    # and archive creation, so progress.json and its content/ files are one
    # consistent checkpoint snapshot.
    from .progress_store import _progress_lock

    with _progress_lock(requested_root / "progress.json"):
        return _create_backup_archive_locked(data_dir, archive_path)


def _create_backup_archive_locked(data_dir: str | Path, archive_path: str | Path) -> dict:
    """Create one compressed snapshot while the progress lock is held."""
    requested_root = _reject_symlinked_path_components(
        data_dir, "Backup source directory"
    )
    root = requested_root.resolve()
    output = _reject_symlinked_path_components(
        archive_path, "Backup archive output"
    )
    if not root.is_dir():
        raise BackupError("Backup source directory is unavailable.")

    selected = []
    for required in REQUIRED_FILES:
        path = root / required
        if not path.is_file() or path.is_symlink():
            raise BackupError("Backup is incomplete; required state is missing.")
        selected.append(path)

    # Preserve the Gemini request/input budget ledger when present. It is
    # optional for legacy snapshots so older verified backups remain readable.
    for optional in OPTIONAL_STATE_FILES:
        path = root / optional
        if path.exists():
            if not path.is_file() or path.is_symlink():
                raise BackupError("Backup optional state file is invalid.")
            selected.append(path)

    # Progress checkpoints externalize article/research records under content/,
    # while research_pipeline keeps its reusable official-source cache under
    # research/. Include both so a restore does not silently lose cached work
    # and repeat completed source retrieval or Gemini processing.
    for directory_name in ("content", "research"):
        data_directory = root / directory_name
        if data_directory.exists():
            if data_directory.is_symlink() or not data_directory.is_dir():
                raise BackupError(
                    f"Backup {directory_name} directory is invalid."
                )
            for path in sorted(data_directory.rglob("*")):
                if path.is_symlink():
                    raise BackupError("Backup source contains a symbolic link.")
                if path.is_file():
                    selected.append(path)

    files = []
    for path in selected:
        relative = _safe_relative(path.relative_to(root).as_posix())
        files.append({
            "path": relative,
            "size": path.stat().st_size,
            "sha256": _sha256_file(path),
        })

    manifest = {
        "format_version": 1,
        "files": files,
    }
    manifest_bytes = json.dumps(
        manifest, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    # Enforce restore limits before spending time or disk space compressing.
    # The verifier repeats these checks on every archive received from elsewhere.
    if len(files) + 1 > MAX_ARCHIVE_ENTRIES:
        raise BackupError("Backup contains too many files to archive safely.")
    if len(manifest_bytes) > MAX_MANIFEST_BYTES:
        raise BackupError("Backup manifest exceeds its size limit.")
    if sum(item["size"] for item in files) + len(manifest_bytes) > MAX_UNPACKED_BYTES:
        raise BackupError("Backup source exceeds the allowed uncompressed size.")
    output.parent.mkdir(parents=True, exist_ok=True)
    output = _reject_symlinked_path_components(
        output, "Backup archive output"
    )
    temporary_paths = []
    compression_methods = (
        (zipfile.ZIP_DEFLATED, 9),
        (zipfile.ZIP_LZMA, 6),
    )
    chosen_compression = None
    try:
        # Build candidates on disk (not in memory) and keep the smallest valid
        # archive. DEFLATE level 9 is fast and widely compatible; ZIP_LZMA can
        # shrink text-heavy state further but may take longer. No source files
        # are omitted, and the manifest remains identical across candidates.
        for compression, level in compression_methods:
            with tempfile.NamedTemporaryFile(
                dir=output.parent, prefix=".backup-", suffix=".tmp", delete=False
            ) as handle:
                candidate = Path(handle.name)
            temporary_paths.append(candidate)
            with zipfile.ZipFile(
                candidate, "w", compression=compression, compresslevel=level
            ) as archive:
                archive.writestr(MANIFEST_NAME, manifest_bytes)
                for path, entry in zip(selected, files):
                    archive.write(path, entry["path"])
        best = min(temporary_paths, key=lambda candidate: candidate.stat().st_size)
        if best.stat().st_size > MAX_ARCHIVE_BYTES:
            raise BackupError("Compressed backup exceeds the allowed upload size.")
        # Verify the selected candidate before replacing any previous local
        # snapshot. ZIP readers support both methods; file hashes protect data.
        verify_backup_archive(best)
        with zipfile.ZipFile(best, "r") as archive:
            chosen_compression = archive.getinfo(MANIFEST_NAME).compress_type
        os.replace(best, output)
    finally:
        for candidate in temporary_paths:
            if candidate.exists():
                candidate.unlink()

    return {
        "archive": str(output),
        "archive_bytes": output.stat().st_size,
        "file_count": len(files),
        "compression": "lzma" if chosen_compression == zipfile.ZIP_LZMA else "deflate",
        "manifest_sha256": hashlib.sha256(
            json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest(),
    }


def verify_backup_archive(archive_path: str | Path) -> dict:
    """Validate archive structure, limits, required files, and every file hash."""
    try:
        if Path(archive_path).stat().st_size > MAX_ARCHIVE_BYTES:
            raise BackupError("Backup archive exceeds the allowed compressed size.")
        with zipfile.ZipFile(archive_path, "r") as archive:
            infos = archive.infolist()
            if len(infos) > MAX_ARCHIVE_ENTRIES:
                raise BackupError("Backup archive contains too many entries.")
            names = [info.filename for info in infos]
            if len(names) != len(set(names)) or MANIFEST_NAME not in names:
                raise BackupError("Backup archive has duplicate or missing entries.")
            manifest_info = archive.getinfo(MANIFEST_NAME)
            if manifest_info.file_size > MAX_MANIFEST_BYTES:
                raise BackupError("Backup manifest exceeds its size limit.")
            if sum(info.file_size for info in infos) > MAX_UNPACKED_BYTES:
                raise BackupError("Backup archive exceeds the restore size limit.")
            for info in infos:
                if info.is_dir():
                    continue
                if info.filename != MANIFEST_NAME:
                    _safe_relative(info.filename)
                if info.file_size < 0:
                    raise BackupError("Backup archive contains an invalid entry.")
            manifest = json.loads(
                archive.read(MANIFEST_NAME),
                parse_constant=lambda value: (_ for _ in ()).throw(
                    ValueError(f"Invalid JSON constant: {value}")
                ),
            )
            if (
                not isinstance(manifest, dict)
                or isinstance(manifest.get("format_version"), bool)
                or manifest.get("format_version") != 1
                or not isinstance(manifest.get("files"), list)
            ):
                raise BackupError("Backup manifest is invalid.")

            expected = {}
            for item in manifest["files"]:
                if not isinstance(item, dict):
                    raise BackupError("Backup manifest is invalid.")
                name = _safe_relative(item.get("path", ""))
                size = item.get("size")
                digest = item.get("sha256")
                if (
                    isinstance(size, bool) or not isinstance(size, int) or size < 0
                    or not isinstance(digest, str) or len(digest) != 64
                    or any(ch not in "0123456789abcdef" for ch in digest)
                    or name in expected
                ):
                    raise BackupError("Backup manifest is invalid.")
                expected[name] = item

            if not set(REQUIRED_FILES).issubset(expected):
                raise BackupError("Backup is missing required state files.")
            actual_names = set(names) - {MANIFEST_NAME}
            if actual_names != set(expected):
                raise BackupError("Backup archive does not match its manifest.")

            for name, item in expected.items():
                info = archive.getinfo(name)
                if info.file_size != item["size"]:
                    raise BackupError("Backup file size verification failed.")
                digest_state = hashlib.sha256()
                with archive.open(name) as stream:
                    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                        digest_state.update(chunk)
                if digest_state.hexdigest() != item["sha256"]:
                    raise BackupError("Backup file integrity verification failed.")
            return manifest
    except BackupError:
        raise
    except (OSError, zipfile.BadZipFile, KeyError, ValueError, TypeError) as error:
        raise BackupError("Backup archive could not be verified.") from error


def restore_backup_archive(archive_path: str | Path, destination: str | Path) -> dict:
    """Restore only into a new or empty directory after complete verification."""
    manifest = verify_backup_archive(archive_path)
    # Check every existing component, not just the final path. A symlinked
    # parent can redirect an apparently new destination outside the intended
    # restore root while still passing a resolved-path containment check.
    target = _reject_symlinked_path_components(
        destination, "Restore destination"
    )
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise BackupError("Restore destination must be a new or empty directory.")
    target.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(archive_path, "r") as archive:
            for item in manifest["files"]:
                name = _safe_relative(item["path"])
                output = target.joinpath(*PurePosixPath(name).parts)
                output.parent.mkdir(parents=True, exist_ok=True)
                # Recheck containment after resolving parent directories.
                if target.resolve() not in output.parent.resolve().parents and output.parent.resolve() != target.resolve():
                    raise BackupError("Restore path escaped its destination.")
                with archive.open(name) as source, output.open("xb") as sink:
                    while True:
                        chunk = source.read(1024 * 1024)
                        if not chunk:
                            break
                        sink.write(chunk)

        # A valid ZIP and matching hashes prove byte integrity, not that the
        # recovered application state is structurally usable. Validate the
        # required registries and any optional Gemini ledger before accepting
        # this directory as a restore candidate.
        from .progress_store import load_progress
        from .topic_manager import load_topics

        load_progress(target / "progress.json", include_content=True)
        load_topics(target / "topics.json")

        ledger_path = target / "gemini_usage.json"
        if ledger_path.exists():
            from .ai_controls import _normalize_ledger, MAX_LEDGER_BYTES, _reject_json_constant

            if ledger_path.stat().st_size > MAX_LEDGER_BYTES:
                raise BackupError("Restored Gemini usage ledger exceeds its size limit.")
            try:
                ledger_data = json.loads(
                    ledger_path.read_text(encoding="utf-8"),
                    parse_constant=_reject_json_constant,
                )
                _normalize_ledger(ledger_data)
            except (OSError, UnicodeDecodeError, ValueError, TypeError, RecursionError) as error:
                raise BackupError("Restored Gemini usage ledger failed validation.") from error
    except Exception as error:
        # Never leave a partially restored tree that could be mistaken as valid.
        for path in sorted(target.rglob("*"), reverse=True):
            if path.is_file() or path.is_symlink():
                path.unlink()
            elif path.is_dir():
                path.rmdir()
        if isinstance(error, BackupError):
            raise
        raise BackupError("Backup state contents failed application validation.") from error
    return {"file_count": len(manifest["files"]), "restored": True}


class DropboxClient:
    """Minimal Dropbox API client using a refresh token and least-privilege app."""

    def __init__(self, app_key: str, app_secret: str, refresh_token: str, timeout: int = 30):
        if (
            not isinstance(timeout, (int, float))
            or isinstance(timeout, bool)
            or not 1 <= timeout <= 120
        ):
            raise BackupError("Dropbox request timeout must be between 1 and 120 seconds.")
        if not all(isinstance(value, str) and value.strip() for value in (
            app_key, app_secret, refresh_token
        )):
            raise BackupError("Dropbox credentials are not configured.")
        self.app_key = app_key
        self.app_secret = app_secret
        self.refresh_token = refresh_token
        self.timeout = timeout
        self._access_token = None

    def _request(self, url: str, data: bytes, headers: dict) -> bytes:
        request = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            with _dropbox_opener().open(request, timeout=self.timeout) as response:
                raw = response.read(MAX_API_RESPONSE_BYTES + 1)
                if len(raw) > MAX_API_RESPONSE_BYTES:
                    raise BackupError("Dropbox API response exceeded the safe size limit.")
                return raw
        except urllib.error.HTTPError as error:
            # Classify only Dropbox's explicit missing-path response. Other
            # authorization, permission, conflict, and server errors must not
            # trigger folder creation attempts.
            try:
                error_body = error.read(MAX_API_RESPONSE_BYTES + 1)
                if len(error_body) <= MAX_API_RESPONSE_BYTES:
                    payload = json.loads(error_body)
                    detail = payload.get("error", {}) if isinstance(payload, dict) else {}
                    path_detail = detail.get("path", {}) if isinstance(detail, dict) else {}
                    if (
                        error.code == 409
                        and isinstance(detail, dict)
                        and detail.get(".tag") == "path"
                        and isinstance(path_detail, dict)
                        and path_detail.get(".tag") == "not_found"
                    ):
                        raise DropboxNotFoundError("Dropbox backup folder does not exist.") from error
            except (ValueError, TypeError, json.JSONDecodeError):
                pass
            # Do not include response bodies, URLs, or credentials in exceptions/logs.
            raise BackupError("Dropbox rejected a backup request.") from error
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise BackupError("Dropbox could not be reached.") from error

    def access_token(self) -> str:
        if self._access_token:
            return self._access_token
        basic = base64.b64encode(
            f"{self.app_key}:{self.app_secret}".encode()
        ).decode()
        body = urllib.parse.urlencode({
            "grant_type": "refresh_token",
            "refresh_token": self.refresh_token,
        }).encode()
        raw = self._request(
            "https://api.dropbox.com/oauth2/token",
            body,
            {
                "Authorization": f"Basic {basic}",
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        try:
            payload = json.loads(raw)
            token = payload.get("access_token")
            if not isinstance(token, str) or not token:
                raise ValueError("missing token")
        except (ValueError, TypeError, json.JSONDecodeError) as error:
            raise BackupError("Dropbox authorization response was invalid.") from error
        self._access_token = token
        return token

    def upload(self, local_path: str | Path, remote_path: str) -> dict:
        path = Path(local_path)
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_ARCHIVE_BYTES:
            raise BackupError("Backup archive is missing, unsafe, or too large.")
        # The public upload method is a trust boundary: callers cannot bypass
        # integrity verification by invoking it without the orchestration layer.
        verify_backup_archive(path)
        remote_path = _validate_remote_backup_path(remote_path)
        # A first verified upload may be the operation that initializes the
        # dedicated snapshots folder. Ensure it exists before files/upload;
        # restore/list workflows must not be required to run first.
        self._ensure_snapshots_folder()
        token = self.access_token()
        argument = json.dumps({
            "path": remote_path,
            "mode": "add",
            "autorename": False,
            "mute": True,
            "strict_conflict": True,
        })
        raw = self._request(
            f"{DROPBOX_CONTENT}/files/upload",
            path.read_bytes(),
            {
                "Authorization": f"Bearer {token}",
                "Dropbox-API-Arg": argument,
                "Content-Type": "application/octet-stream",
            },
        )
        try:
            result = json.loads(raw)
            if (
                not isinstance(result, dict)
                or result.get("path_lower") != remote_path.lower()
                or result.get("path_display") != remote_path
                or isinstance(result.get("size"), bool)
                or not isinstance(result.get("size"), int)
                or not 0 <= result["size"] <= MAX_ARCHIVE_BYTES
                or not isinstance(result.get("rev"), str)
                or not result["rev"].strip()
            ):
                raise ValueError("unexpected upload acknowledgement")
            return {
                "path": result["path_display"],
                "size": result["size"],
                "rev": result["rev"],
            }
        except (ValueError, KeyError, TypeError, json.JSONDecodeError) as error:
            raise BackupError("Dropbox did not confirm the uploaded backup.") from error

    def _api_json(self, endpoint: str, payload: dict | None = None) -> dict:
        token = self.access_token()
        body = json.dumps(payload or {}).encode()
        raw = self._request(
            f"{DROPBOX_API}/{endpoint}",
            body,
            {
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
        )
        try:
            result = json.loads(raw)
            if not isinstance(result, dict):
                raise ValueError("unexpected response")
            return result
        except (ValueError, TypeError, json.JSONDecodeError) as error:
            raise BackupError("Dropbox returned an invalid API response.") from error

    def _ensure_snapshots_folder(self) -> dict:
        """Return the first snapshots listing page, creating the folder only if absent."""
        listing_payload = {
            "path": "/snapshots",
            "recursive": False,
            "include_deleted": False,
        }
        try:
            result = self._api_json("files/list_folder", listing_payload)
        except DropboxNotFoundError:
            # Create the folder only when Dropbox explicitly reports path/not_found.
            # Authentication, permission, network, and other failures propagate.
            try:
                self._api_json("files/create_folder_v2", {
                    "path": "/snapshots",
                    "autorename": False,
                })
            except BackupError:
                # A concurrent first-use run may have created it; the following
                # listing is authoritative and will surface any real failure.
                pass
            result = self._api_json("files/list_folder", listing_payload)
        if not isinstance(result, dict) or not isinstance(result.get("entries"), list):
            raise BackupError("Dropbox backup listing was invalid.")
        return result

    def list_backups(self, folder: str = "/snapshots") -> list[dict]:
        """List all backup metadata pages; never downloads or deletes remote files."""
        if folder != "/snapshots":
            raise BackupError("Dropbox backup folder must be /snapshots.")
        result = self._ensure_snapshots_folder()
        backups = []
        seen_cursors = set()
        page_count = 0
        while True:
            page_count += 1
            if page_count > MAX_BACKUP_LIST_PAGES:
                raise BackupError("Dropbox backup listing exceeded its page limit.")
            entries = result.get("entries")
            if not isinstance(entries, list):
                raise BackupError("Dropbox backup listing was invalid.")
            for entry in entries:
                if (
                    isinstance(entry, dict)
                    and entry.get(".tag") == "file"
                    and isinstance(entry.get("name"), str)
                    and re.fullmatch(r"saas-pricing-lab-[0-9]+-[0-9]+\.zip", entry["name"])
                    and isinstance(entry.get("path_display"), str)
                    and entry.get("path_display") == (
                        folder.rstrip("/") + "/" + entry["name"]
                    )
                    and isinstance(entry.get("size"), int)
                    and not isinstance(entry.get("size"), bool)
                    and 0 <= entry["size"] <= MAX_ARCHIVE_BYTES
                ):
                    backups.append({
                        "name": entry["name"],
                        "path": entry["path_display"],
                        "size": entry["size"],
                        "rev": entry.get("rev"),
                        "server_modified": entry.get("server_modified"),
                    })
            if result.get("has_more") is not True:
                break
            cursor = result.get("cursor")
            if (
                not isinstance(cursor, str)
                or not cursor
                or cursor in seen_cursors
            ):
                raise BackupError("Dropbox backup listing pagination was invalid.")
            seen_cursors.add(cursor)
            result = self._api_json("files/list_folder/continue", {"cursor": cursor})
        return sorted(backups, key=lambda item: item.get("server_modified") or "", reverse=True)

    def storage_usage(self) -> dict:
        """Return Dropbox account usage for capacity warnings."""
        result = self._api_json("users/get_space_usage")
        used = result.get("used")
        allocation = result.get("allocation")
        allocated = allocation.get("allocated") if isinstance(allocation, dict) else None
        if (
            isinstance(used, bool) or not isinstance(used, int) or used < 0
            or isinstance(allocated, bool) or not isinstance(allocated, int) or allocated <= 0
        ):
            raise BackupError("Dropbox storage usage response was invalid.")
        return {
            "used_bytes": used,
            "allocated_bytes": allocated,
            "available_bytes": max(0, allocated - used),
            "usage_fraction": min(1.0, used / allocated),
        }

    def download(self, remote_path: str, destination: str | Path) -> dict:
        remote_path = _validate_remote_backup_path(remote_path)
        token = self.access_token()
        request = urllib.request.Request(
            f"{DROPBOX_CONTENT}/files/download",
            data=b"",
            headers={
                "Authorization": f"Bearer {token}",
                "Dropbox-API-Arg": json.dumps({"path": remote_path}),
            },
            method="POST",
        )
        target = _reject_symlinked_path_components(
            destination, "Dropbox download destination"
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        target = _reject_symlinked_path_components(
            target, "Dropbox download destination"
        )
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                dir=target.parent, prefix=".download-", delete=False
            ) as handle:
                temporary = Path(handle.name)
                total = 0
                try:
                    with _dropbox_opener().open(request, timeout=self.timeout) as response:
                        while True:
                            # Read at most one bounded chunk beyond the limit.
                            chunk = response.read(min(1024 * 1024, MAX_ARCHIVE_BYTES - total + 1))
                            if not chunk:
                                break
                            total += len(chunk)
                            if total > MAX_ARCHIVE_BYTES:
                                raise BackupError("Downloaded backup exceeds the allowed size.")
                            handle.write(chunk)
                except urllib.error.HTTPError as error:
                    raise BackupError("Dropbox rejected a backup download.") from error
                except (urllib.error.URLError, TimeoutError, OSError) as error:
                    raise BackupError("Dropbox backup download was interrupted.") from error
            verify_backup_archive(temporary)
            os.replace(temporary, target)
        finally:
            if temporary is not None and temporary.exists():
                temporary.unlink()
        return {"path": str(target), "size": target.stat().st_size}


def client_from_environment() -> DropboxClient:
    """Build a client from GitHub Actions secrets; never read secrets from files."""
    return DropboxClient(
        os.getenv("DROPBOX_APP_KEY", ""),
        os.getenv("DROPBOX_APP_SECRET", ""),
        os.getenv("DROPBOX_REFRESH_TOKEN", ""),
    )
