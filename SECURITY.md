# Security

This software handles sensitive health information. Run it on a trusted, updated device with a separate user account, full-disk encryption and protected backups. Choose a profile outside the source checkout. Review operating-system permissions, sync settings and database access. Keep credentials outside the repository, terminal transcripts and shared screenshots.

The local MCP reader should receive only the access needed for its approved snapshot. The writer and reader database identities have different purposes. Do not give an assistant writer credentials. A local server and an approved snapshot do not protect against a compromised machine, an overprivileged client, logs, backups or downstream disclosure. Inspect the configuration and client behavior before connecting.

Back up the profile and any necessary database state to an encrypted location you control. Keep recovery material accessible separately. Restore into a separate test location and check that sources, decisions and approved evidence can be read. The archive itself is sensitive and backup creation alone does not establish recoverability.

Do not put real patient information, credentials, database connection strings, private logs or exploit details in public issues or pull requests. If you discover a security issue, avoid publishing details until maintainers can assess it. No private reporting address is specified in this release. Contact the project maintainer through a trusted private channel if one is available.
