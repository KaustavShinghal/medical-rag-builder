# Troubleshooting

- **Command or module not found:** Activate the environment where the package is installed and run `python -m medrag.builder --help`. Use Python 3.12. Check that `--profile` appears before the subcommand.
- **A PDF cannot be read:** Install the optional PDF dependencies and verify the file opens locally. An extracted page is a reading to review, not proof that its contents are correct. A scan may require a separately supplied reading.
- **A finding is missing:** Check the selected profile, source, page, identity decision and approval status. Search coverage is limited to the available approved scope. A held item is not a confirmed absence.
- **Identity, date or text is unclear:** Hold the item. Consult the original page and a knowledgeable person. Distinguish the report date from the date of a specimen or earlier historical event. Do not infer a date or patient identity.
- **Database or MCP connection fails:** Check the dedicated local PostgreSQL service, pgvector, provisioned database and roles, reader and writer connection settings, and the exact database confirmation name. Do not paste credentials into an issue. Full MCP setup is for a compatible POSIX environment.
- **A snapshot is stale:** Review and publish the updated profile again before serving it. Confirm the affected result against its source.
- **Restore fails:** Keep the original backup intact. Restore into a nonexistent test directory, check disk space and permissions, then inspect the restored source, decisions and findings. Creating a backup alone does not prove recovery works.
- **Unexpected answer or conflict:** Inspect source excerpts and page references, look for counterevidence, use the claim review tools and withhold conclusions that remain unresolved. See [assistant.md](assistant.md).

Use fictional examples when seeking help. Never post personal records, private paths, access tokens, database URLs or sensitive logs publicly.
