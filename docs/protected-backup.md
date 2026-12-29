# Local encrypted checkpoints

Try this with the [fictional demo](../START_HERE.md) first. This optional command makes a standard passphrase-encrypted GnuPG file containing the builder's verified ZIP. It includes local profile state, review decisions and original documents. Keep PostgreSQL backups, client histories, exported snapshots, credentials and recovery arrangements separate. The plain builder command `backup` still writes an unencrypted ZIP.

## Before you start

- Use a trusted device, the builder's Python environment, a private interactive terminal and an updated GnuPG 2.x installed on a trusted PATH. The command needs `gpg` (Windows `gpg.exe`) with loopback passphrase input, `--no-symkey-cache` and a matching `gpgconf` beside it. No separate key pair or model account is needed. Run `gpg --version` to check your installation.
- Choose private, local, encrypted, unsynced storage outside the checkout. Check actual access and sync settings yourself. Avoid shared, networked or cloud-backed folders. Close other writers. Use filenames without identifiers, as paths can appear in shell history. The archive size and filesystem timestamps remain visible.
- Create a separate scratch directory outside the profile. On Linux use an owner-only directory such as `mkdir -m 700 /private/scratch` under an existing private parent. In WSL use the Linux filesystem with appropriate permissions. On Windows use an access-controlled directory such as `C:\Private\scratch` with private inherited permissions on every new file. The tool cannot verify Windows ACLs, disk encryption or sync status. If unsure, stop before handling personal data.
- Scratch temporarily contains **plaintext ZIPs** and an isolated GnuPG home. Allow space for about two backup-sized files there, an encrypted copy at the destination and the full uncompressed profile for recovery. Ordinary cleanup cannot guarantee secure erasure. Interruptions, snapshots, swap or crashes may leave readable copies.
- Prepare a unique, long, randomly generated passphrase and arrange independent, private recovery before relying on the archive. The creator requires at least 16 printable characters and a maximum of 512 UTF-8 bytes. Length alone cannot ensure strength. Loss of the passphrase can mean permanent loss of this copy. Enter it only at the hidden prompts. Never put it in a command, environment variable, project file, chat, screenshot or transcript.

## Create and rehearse recovery

Replace the examples with absolute paths. The source profile and all parent directories must already exist. Choose a **new** archive filename and a **new** restore directory. Keep the archive outside the profile.

```sh
python -m medrag.protected_backup create /private/demo /private/demo-01.gpg --scratch /private/scratch
python -m medrag.protected_backup verify /private/demo-01.gpg --scratch /private/scratch
python -m medrag.protected_backup restore /private/demo-01.gpg /private/rehearsal --scratch /private/scratch
python -m medrag.builder --profile /private/rehearsal status
python -m medrag.builder --profile /private/rehearsal query "sample marker"
```

In PowerShell, use the same arguments with Windows paths, for example

```powershell
python -m medrag.protected_backup create C:\Private\demo C:\Private\demo-01.gpg --scratch C:\Private\scratch
python -m medrag.protected_backup verify C:\Private\demo-01.gpg --scratch C:\Private\scratch
python -m medrag.protected_backup restore C:\Private\demo-01.gpg C:\Private\rehearsal --scratch C:\Private\scratch
```

Creation asks twice, encrypts with GnuPG symmetric AES-256 and decrypts the result locally. It requires GnuPG integrity confirmation, compares the decrypted ZIP's SHA-256 to the original verified ZIP, checks members and hashes again and reads back the encrypted copy before publishing its final name. GnuPG receives the passphrase over a private pipe with symmetric caching disabled. GnuPG may start a temporary agent. Cleanup asks `gpgconf` to stop only the agent for this new temporary home. Python and GnuPG hold sensitive data in memory during processing. Memory wiping is not guaranteed.

Verification independently prompts for the passphrase and checks decryption, integrity and ZIP contents. It cannot identify the author or establish whether this is the latest version. Use only trusted archives. Test a copy from the actual recovery medium after any authorized transfer. The commands do not upload anything.

Restore writes a **plaintext profile**. Inspect its originals, attribution, decisions and approved results. The demo should show the April specimen and the fictional value 42. Check held material remains withheld. A restored profile has no active MCP publication. Keep the old profile and previous known-good backup until recovery has been checked.

## If something goes wrong

A nonzero exit means success was not confirmed. Check the utility version, available space, permissions, passphrase and archive selection. With a failed or interrupted operation, protect and inspect any remaining `.mmb-private-*` scratch folders, `.mmb-sealed-*` destination files and partial restore directories. Clean up only after establishing what is safe to discard. Retry with new destination names. POSIX publication requires hard-link support on the destination volume.

For independent recovery, GnuPG can decrypt the file to a new plaintext ZIP on protected storage. Use a private interactive prompt with symmetric caching disabled, no overwrite and an explicit new output path. Then follow the ordinary [verify and restore instructions](../START_HERE.md). Protect all plaintext copies throughout recovery.

On Windows, the adapter recognizes the path convention of Git for Windows GnuPG when its MSYS runtime is beside the executable. Use a trusted installation. The synthetic integration exercise tested the actual encrypt, read-back, wrong-passphrase, restore and damaged-archive paths, with a temporary random passphrase supplied in process by the test. It did not test physical key custody or every terminal's masking behavior. See [GnuPG operations](https://gnupg.org/documentation/manuals/gnupg/Operational-GPG-Commands.html).
