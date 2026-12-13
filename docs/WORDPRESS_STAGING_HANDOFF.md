# WordPress staging article handoff

## Scope

The WordPress handoff is staging-only and creates drafts, never public posts. It requires the explicit ALLOW_WORDPRESS_DRAFTS opt-in, a reviewed article with passing quality checks, and the dedicated SaaS Automation role (and no additional roles). The normal starter workflow does not call this handoff.

## Article fields

The handoff converts reviewed Markdown to sanitized HTML, creates a plain-text excerpt (300 characters by default), and sends title, body, excerpt, and optional featured media ID to WordPress. SEO-plugin-specific metadata is intentionally not written until the site owner's active SEO plugin and supported REST fields are confirmed; no plugin-specific fields are guessed.

## Featured images

Call create_wordpress_draft(..., featured_image={...}) only when a reviewed, authorized image is already available:

- filename: simple filename using letters, numbers, dots, underscores, or hyphens.
- image_bytes: binary image data.
- alt_text: concise, descriptive alternative text.
- content_type: optional explicit MIME type matching the image bytes.

Only JPEG, PNG, and WebP are accepted, up to 10 MB. Image content is checked against its file signature; filenames and alt text are validated. A SHA-256-derived media slug makes retries idempotent. Existing media is reused only when its type and alt text match. Ambiguous upload outcomes are resolved by a read-only lookup; a second upload is not blindly sent.

The image is attached as the draft's featured_media value and is verified along with the draft content. The verified media ID and source URL are checkpointed with the draft record. This code does not generate or select article artwork.

## Recovery and safety

- Media uploads are checked by deterministic content fingerprint before upload.
- A transport failure after upload triggers a read-only lookup, never an automatic second upload.
- Draft creation verifies the exact post by its returned ID.
- Draft verification includes the excerpt and featured media ID when supplied.
- An uncertain draft-create result is checkpointed and later runs remain read-only until the exact draft is found.
- Authenticated requests reject redirects and use HTTPS on the approved host list.
- The automated publisher independently restricts writes to staging.saaspricinglab.com.
- No publishing endpoint or publish status is used.

## Not yet authorized or assumed

No live-site writes, scheduled publishing, WordPress draft creation, staging media upload, or staging end-to-end test is performed by CI. CI uses fake transports and local fixtures only. A separate owner-approved staging test is required before using real WordPress credentials. Do not enable ALLOW_WORDPRESS_DRAFTS or provide staging credentials to a workflow until that approval is given.

SEO metadata remains limited to core WordPress fields until the active SEO plugin and its REST integration are identified and tested.
