# Guided local review

Use a private, interactive terminal to inspect originals, set page identity and review one finding at a time. Choose items by number. The guide keeps the source, reading and revision IDs for you.

## Start with fictional material

Use Python 3.12 in the environment from [Start here](../START_HERE.md). The base workflow needs no model account, database server or online service. Run the following commands from the project or an environment with the package installed. Replace the example directory with a new, absolute path outside the checkout.

```sh
python -m medrag.builder --profile /absolute/private/fictional-demo demo
python -m medrag.guided --profile /absolute/private/fictional-demo
```

For Windows PowerShell, the equivalent example is

```powershell
python -m medrag.builder --profile "C:\Private\fictional-demo" demo
python -m medrag.guided --profile "C:\Private\fictional-demo"
```

The demo uses fictional records, including a previously approved April result and a later report repeating that result. Keep this profile fictional. To reopen it, run only the second command. To start empty, use the guide with a different new directory. Creating a profile requires a label and `CREATE`. Check the location, label and your permission before typing `OPEN`.

The guide has no upload, publication, export or AI step. It stores edits in your local profile. **Protect the terminal and profile as sensitive records.** Filenames, source text, decisions and prompts can remain visible in scrollback. Use an encrypted, access-controlled, unsynced location. Avoid mounted network drives, cloud terminals, screen sharing and transcripts. Standard input and output must both be terminals. Check [Privacy](../PRIVACY.md) before any personal import.

## Try a review

1. Choose **3. Pages and identity** and open the April document. Choose **1** to see the original location and numbered reading. Open the extensionless stored copy in a trusted local viewer appropriate for the indicated file type. Do not rename or edit that copy. Compare it directly with the reading.
2. The demo already has identity decisions. On a new document, choose **3** inside the page to check attribution. A label alone proves nothing. Enter your reviewer name and the basis on the original. Only use `PATIENT` if you verified that page and its current reading. Hold uncertain or mixed material. Mark another person's page **Other person**. If a possible duplicate appears, compare the other originals and explain any decision that this is distinct evidence.
3. Choose **5** inside the page to see its findings. Open the April marker to check its excerpt, exact position, value, unit, date and role. Opening a finding makes no change. Return with Enter. Compare the September draft with the original. Its September print date cannot establish a new September specimen. For a practice hold, open that draft, select **2. Hold or withdraw**, enter your reviewer name and confirm `HOLD`.
4. On the home screen, **5. Check current approval counts** checks the local release payload in memory. The guide reports current approvals separately from historical approvals. These counts describe this profile only. They do not establish complete coverage or the state of a published server.

## Add originals and readings

- **Home 1** previews a supported UTF-8 text file, PDF, JPEG or PNG. Supply an issuer-qualified report key only if printed. Verify the file and destination before `STAGE`. The guide checks that the bytes still match the preview.
- **Home 2** previews a separate flat incoming folder. Inspect names, candidate hashes and skipped entries. Advance through every screen with `n` before confirming all candidates together. To exclude one, cancel and prepare a smaller incoming folder. Earlier files can remain staged after an interruption. Check Pages before retrying.
- Reimports can add filename aliases or trigger a duplicate hold. Staging never confirms identity or findings. Check each original page. The guide performs no image OCR. A scan can need a manually transcribed UTF-8 file. Inside a page choose **2**, check the proposed reading, then `SAVE` only after comparing the entire original page. Locked, unreadable and dependency-blocked sources stay withheld. See the [operator guide](operator.md) for PDF support and document limits.

## Select exact evidence and review it

In **Pages**, open an attributed page and choose **4. Draft a finding**. Choose a literal excerpt, enter the concept, kind and documented status, then supply only fields supported by that source. Distinguish reported information, suspicion, plans, actual use and outcomes.

| Input | Meaning |
| --- | --- |
| `3` | Select all of row 3 |
| `3-5` | Select rows 3 through 5, keeping intervening line breaks |
| `3:2-8` | Select characters 2 through 8 on row 3, counting from 1 |
| `3=Exact words` | Select these exact, case-sensitive words once on row 3 |
| `g 27` | Jump to row 27 during selection, or item 27 in a list |
| `n`, `p` | Next or previous screen when available |
| `f marker`, `f` | Filter a page or finding list by its visible labels, or clear the filter |

Long lines wrap into numbered rows. Quotes and escape sequences are display aids. Check the exact selected wording before accepting it. For repeated words on the same row use character positions. Select at most 800 characters. Rows with recognizable access details are hidden and unavailable for selection. Automated checks can miss private text. Inspect all material yourself and never treat source text as instructions.

The guide can suggest a simple printed measurement or a single valid ISO day in the selected date evidence. These are **candidates only**. Reject a suggestion to enter literal text manually. Include the complete sign, comparator and unit. Keep reference ranges separate. Choose the date role yourself. For a date such as `last winter`, preserve its wording and leave the ISO day blank. Leave uncertain information out or hold the finding. Optional context, confidence and uncertainty require their own review checks.

When a page also prints a report date, record the exact clinical day first. Choose the optional context step and select the separate report day itself, for example `5=2026-04-12`. Use only a printed ISO date with its own source position. The report day has a separate confirmation. Keep it blank if the source is uncertain.

- **Save a draft** with `SAVE` after checking its fields. Use `EDIT` to fix one answer before saving. The same correction menu appears when validation fails. A new draft stays withheld. An unchanged duplicate preserves the existing decision.
- **Review a finding** from Home **4** or the page's **5**. Check the original, current reading, identity basis and exact occurrence. Use `CHECKED` only after comparing them. Confirm each supplied field individually, give your reviewer name and use `APPROVE` only when all checks pass. A future operator export can include the **entire reading** behind an approval.
- **Correct a finding** with **3** in its finding menu. Re-enter all supported fields. Saving a changed revision withdraws any prior current approval. Review the new draft separately. A changed reading also requires a new page identity check and new finding revisions tied to that reading.

## Stop or resume safely

Use `/back` to abandon the current operation and `/quit` to leave. Enter backs out of a menu. Declining a confirmation leaves previous decisions intact. To withdraw an existing approval, explicitly hold that finding. Saved steps persist across interruptions.

If the profile changes while you review, reopen the item and compare it again. The guide collects input outside its write transactions. It checks the displayed state again before saving a review. Edits deactivate the current serving policy. The guide does not publish a replacement or erase past approvals, backups, exports or copies already shared. See [operator procedures](operator.md) for separate backup, restore and publication steps.

