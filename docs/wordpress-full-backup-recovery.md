# SaaS Pricing Lab — Full WordPress Backup and Recovery Runbook

## Purpose and scope

This runbook covers the live WordPress site and the hosting account. It is separate from the application's Dropbox checkpoint backup.

The existing automation backup protects application state such as progress, topics, saved research, and article checkpoints. It does **not** contain the WordPress database, uploaded media, themes, plugins, or the complete hosted site.

The hosting account is managed through SpeedyConnect using DirectAdmin. The exact options visible depend on the hosting plan and account permissions. This runbook is preparation only: it does not connect to the hosting account, create a backup, change a schedule, or restore anything.

## Preferred backup: DirectAdmin user-level Site Backup

DirectAdmin documents its user-level backup as a backup of the account's website/domain data and database data. The user-level interface is also called Site Backup. The documented navigation is:

**DirectAdmin → Advanced Features → Create/Restore Backups**

When preparing a full site backup, select the applicable categories:

- **Website Data / Domains Directory** — includes the domain files, such as WordPress core, themes, plugins, configuration files, and uploaded media under the account's domain directories.
- **Database Settings** — includes database users and settings.
- **Database Data** — includes the WordPress database contents (posts, pages, settings, users, plugin data, and other tables).
- **Subdomains Lists** — include this if the account hosts the staging subdomain or any other subdomains that should be recoverable.
- **FTP Accounts / FTP Settings** — include if those account settings are needed for recovery.
- **E-mail** — include the relevant email account list, messages, filters, and forwarding settings only if this hosting account also stores mail that must be preserved.
- **Trash** — optional; normally not required for a website recovery point.

For a complete account-level recovery point, include all website/domain data and both database settings and database data. Do not assume that a files-only backup is sufficient: WordPress content and configuration are stored partly in the database and partly in files.

Use the DirectAdmin backup creation action and wait for the panel to report completion. Do not start a restore as part of backup creation.

### Important scheduling limitation

DirectAdmin's documented user-level Create/Restore Backups interface does not provide scheduling. Scheduled backups are configured at a higher Admin or Reseller level. If the account does not show a scheduling option, ask SpeedyConnect whether it provides scheduled full-account backups and whether remote storage is included. Do not try to create a cron job or use an undocumented API from a restricted shared-hosting account.

## Off-site storage

A backup stored only inside the same hosting account is not sufficient protection against account loss or hosting failure.

After DirectAdmin finishes creating the archive:

1. Download the completed backup archive to a trusted device.
2. Keep an independent copy outside the hosting account.
3. Upload a copy to the connected Dropbox app folder if the archive fits the available storage quota.
4. Keep the original archive until the off-site copy has been checked.
5. Record the backup date, archive size, and filename in a private backup log. Do not record passwords, database credentials, or private keys in that log.

Dropbox Basic has a limited storage quota. Do not assume a full account backup will fit. If it does not, retain the archive locally and ask the host about included remote backup storage or another storage option before deleting anything.

Do not enable automatic remote retention deletion until the archive count, storage quota, and restore process have been verified.

## Backup verification

A successful backup message is not enough by itself. Before relying on a backup:

- Confirm that the archive exists and has a plausible non-zero size.
- Confirm that the archive includes the WordPress domain files and the database settings/data categories.
- Confirm that the staging subdomain is included if staging must also be recoverable.
- Keep a second copy outside the hosting account.
- If the panel offers an integrity check, run it and retain the result.
- Do not open or share the archive publicly; it may contain private user data, password hashes, database credentials, and configuration secrets.

A file listing alone does not prove that the database can be restored. The strongest verification is a controlled restore into a separate test account or isolated staging environment, followed by a functional check of the restored site. Do not test by restoring over the live production site.

## Recovery procedure

A recovery must be deliberate and should be coordinated with SpeedyConnect if the account is shared-hosting or the panel does not expose all required controls.

1. Identify the most recent verified full-account backup and preserve an untouched copy.
2. Confirm the target domain, subdomains, PHP/runtime requirements, and database service are available.
3. Use DirectAdmin's documented restore interface for the matching user backup, or ask SpeedyConnect to perform the restore if the account lacks permission.
4. Confirm that both the website files and database data are restored. Restoring only one side can leave WordPress incomplete.
5. Check the WordPress front end, WordPress admin, media library, key pages, permalinks, plugins, theme, and forms.
6. Check staging separately if it is part of the recovery scope.
7. Review site URLs and HTTPS after a move or restore. Do not change production DNS as part of a routine restore test.
8. Keep the original backup until the restored site has been checked and the owner confirms it is correct.

DirectAdmin's restore interface starts a restore task; it is not a harmless preview. Never click Restore merely to inspect a backup. A production restore can overwrite current files or database contents.

## Separate automation backup

Continue using the existing GitHub Actions progress artifact and Dropbox automation snapshot for the automation's own state. Those backups are complementary to, not substitutes for, the DirectAdmin full-account backup.

The automation snapshot should remain independently verified and should not be mixed with the WordPress archive in the same restore procedure.

## Owner / hosting checks still required

These items cannot be confirmed from the code repository:

- Whether the SpeedyConnect DirectAdmin account exposes Create/Restore Backups and the full set of website/database options.
- Whether the hosting plan includes provider-managed daily backups, their retention period, and whether restores cost extra.
- Whether the staging subdomain is in the same DirectAdmin user account as the production site.
- The actual size of a full account backup and whether it fits the available off-site storage.
- Whether the provider can perform a restore to an isolated staging location for a recovery drill.

Do not send hosting passwords, database passwords, application passwords, or backup archives in this repository or in chat. If provider support is needed, use the host's secure support channel.

## DirectAdmin documentation reference

The steps above follow the official DirectAdmin backup documentation:

- [DirectAdmin — Backup / Restore / Migration](https://docs.directadmin.com/directadmin/backup-restore-migration/index.html) describes the user-level **Site Backup** interface, including Website Data / Domains Directory, Subdomain Lists, Database Settings, and Database Data.
- DirectAdmin documents that user-level Site Backup archives are stored under the account's `backups` directory and that this user-level interface has no scheduling option. Scheduled backups are configured at Admin or Reseller level, so availability depends on the hosting provider's permissions and plan.
- [DirectAdmin — Restore and recovery](https://docs.directadmin.com/directadmin/backup-restore-migration/restore.html) explains that a restore starts a restore task; it is not a preview.

This documentation describes DirectAdmin's product, not SpeedyConnect's specific hosting configuration. The available options, quotas, remote storage, provider-managed backup schedule, and restore assistance must still be confirmed for this account.

## Launch gate

**Full website backup readiness remains NOT VERIFIED** until a full DirectAdmin account backup has been created, copied off-site, and its contents checked. **Recovery readiness remains NOT VERIFIED** until a separate test restore has been completed successfully or the hosting provider has confirmed and demonstrated a tested restore path.

No WordPress draft creation, editing, publishing, production scheduling, or restore is authorized by this runbook.
