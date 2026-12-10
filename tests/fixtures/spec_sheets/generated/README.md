# Generated spec sheet fixtures

Real spec sheets made by the spec sheet generator (n8n, the Webflow layout page and the PDF
generator), read from staging on 2026-12-09 with GET requests only. Each one was reduced with
`python -m tools.spec_sheets.strip_generated_sheet <in> <out>`: the page drawings, fonts, images
and structure tree are removed, and the page count, form fields, widgets, metadata and the
Subject (the highlight boxes) are kept. So these files test the form contract, not the look.

| File | Template | Sheet generated | Staging file | What it covers |
|---|---|---|---|---|
| `ILL-SH01-SW.pdf` | ilL-Fixture-Template `ILL-SH01-SW` | 2026-11-24 | `…St. Helens [SF] Static White_Spec Sheet_4D9880.pdf` | 4 pages; 11 steps; free Length (step 7) is only `display_step_7`; feed pairs 8/9 and 10/11; 196 highlight boxes, 44 compound `a+b` tags |
| `led-hd-sw.pdf` | ilL-Tape-Neon-Template `led-hd-sw` | 2026-11-20 | `…High Density Static White LED Tape_Spec Sheet_D071AE.pdf` | 2 pages; steps 4 and 5 left off (no options); Length step 6; single-option Start Feed Direction preselected; blank feed length labelled `Endcap`; no highlight boxes |
| `non-cow-sw.pdf` | ilL-Tape-Neon-Template `non-cow-sw` | 2026-11-19 | `…Cowlitz [DB] Static White LED Neon_Spec Sheet_9F987D.pdf` | 3 pages; `IP Rating` step; single-option steps preselected; Length step 5; no highlight boxes (made before the neon rules) |
| `KIT-RA01.pdf` | ilL-Extrusion-Kit-Template `KIT-RA01` | 2026-11-08 | `…Rainier [SF] Extrusion Kit_Spec Sheet_DABD35.pdf` | 2 pages; 4 steps; stock length `2M`; 8 single highlight tags |

`../template_rows.json` holds the real `part_no_configurator` rows of these templates and of
`led-sd-fs` (an `RGB+1840K` CCT code and PCB steps), `cob-sd-sw` (empty steps), `PS-UNIV`
(a power supply) and `led-snf-sw` (an LED sheet with `__coverage_metadata__`).

`tests/portal_unit/test_spec_sheet_contract.py` checks these files against
`docs/SPEC_SHEET_FORM_CONTRACT.md`. When the generator changes its output, replace the file
(strip it the same way), update the table above and the contract.
