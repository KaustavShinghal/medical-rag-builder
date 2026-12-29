# Privacy

Medical records are sensitive. Use this project only with the person's permission and a clear understanding of who can see and operate the computer, profile, database, backups and assistant. A local workflow is not automatically private from other users, administrators, malware, backup software or sync services. Choose an access-controlled, encrypted device and a profile directory outside the code checkout. Check whether that directory is synced before putting records there.

## Checkpoints

1. Before adding a file, confirm you have permission and that the intended profile is for the right person. Files can contain multiple people. Stage the original and inspect each page before creating findings.
2. Record an identity decision for the relevant page. Hold uncertain or mixed attribution until it can be established. A family member's details, reference ranges or copied history must not become the patient's facts by assumption.
3. Read the source carefully. Distinguish a report date from a specimen, event or historical date. Keep exact wording, units, comparators and uncertainty. A later report quoting an earlier result does not make it a new result on the later date.
4. Drafts require a human review before approval. Review against the page, attribution and date. Hold missing or ambiguous details. Search results and OCR or extracted readings are leads, not automatic approval.
5. Before publishing a snapshot to PostgreSQL or connecting an assistant, check the destination, database permissions, approved scope and all people who can receive outputs. An assistant or client can retain or transmit information according to its own settings. Connecting one is a separate disclosure decision.
6. After updates or corrections, inspect the affected evidence and refresh the relevant published snapshot. Take a protected backup and test restoration in a separate location. A backup is sensitive even if the original profile is deleted.

The local profile stores its database as `profile.sqlite3`, immutable source copies under `originals/`, readings, review decisions and approved findings. Published manifests and policy files are also stored in the profile. The ordinary backup ZIP is not encrypted. It preserves the operator profile and excludes the separate PostgreSQL databases and credentials. An exported or published snapshot and database can contain sensitive evidence too. Backup archives and terminal output may contain sensitive content. Check the actual destination of every export, database and backup before sharing, syncing or disposing of it. Deleting one copy does not remove other copies or an assistant's history.

For errors, preserve the source and make a reviewed correction through the available workflow. Do not silently rewrite evidence. If an identity or finding cannot be established, hold it and ask the person or a qualified reviewer for help. See [START_HERE.md](START_HERE.md) and [docs/assistant.md](docs/assistant.md).

## Operator database and revisions

A page version supporting an approved field contributes its **complete reading** to the operator export and PostgreSQL database. This may include text outside the approved span. Any previously approved readings and their review records can remain after withdrawal. A newly supplied reading with no approved field stays out of the next export. The current MCP policy is narrower. Revocation stops future access under that release, but cannot recall data already returned, erase old exports or change a client's chat history. Treat both role files, every local board and terminal transcript as private. Eligibility is enforced by the application. A local user with raw reader credentials has direct database read access beyond the tool presentation. Never distribute the reader configuration or expose database access to a remote assistant.

## Optional tools

Local OCR saves provisional readings inside the private profile, including potentially sensitive OCR mistakes. The ordinary and protected profile backups preserve accepted readings and review history, and exclude the OCR candidate directory. A captured candidate is not automatically an approved assertion. See [OCR handling](docs/ocr.md). The [protected archive command](docs/protected-backup.md) uses temporary readable ZIPs on the encryption host. Protect scratch space, recovery materials and the restored files.

A local MCP can return complete approved series. This may disclose much more than a short search. Explicitly authorize each intended client and scope before use. A client running on the same operating-system account may be able to access other files independently of the tool. Never expose the operator database or transfer a reader config to a remote provider. Model assets are read locally and separately installed. The passage cache contains only derived coordinates of approved excerpts, is scoped by snapshot and is discarded on process exit. Stop the server when use ends.
