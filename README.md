# CodeImmunity 🛡️

**An immune system for your code.** When your body beats an illness, it makes antibodies. CodeImmunity does the same for bugs: every fix you approve becomes a test that guards against that bug.

![How it works](docs/flow.svg)

## The problem
The same kinds of bugs keep coming back. The fix happens, but the lesson gets lost.

## What it does
| Feature | In simple words |
|---|---|
| Run file (`Shift+F9`) | Runs your file and shows a popup if it crashes |
| Solve | A local LLM writes a fix, Docker checks that the file runs, you approve |
| Immunize (`Shift+F8`) | Writes a test that fails before the fix and passes after it |
| Memory | The same buggy function gets your approved fix again |
| Gatekeeper | Re-checks old bugs when you save |
| GitHub CI | Fails the check when an old bug returns |
| Dashboard | Shows fix history, causes and sources |

## Architecture
![Architecture](docs/architecture.svg)

**Immunize** uses four agents: Investigator (finds the cause, with related code retrieved from your project), Antibody Maker (writes the test), Fixer, and Attacker (tries edge cases).

## Quick start
You need VS Code 1.93+, Python 3.10+, Docker, Ollama and Node.js (to build the extension).

```bash
cd extension
npx @vscode/vsce@3.2.1 package --allow-missing-repository --skip-license
```

Then in VS Code: **Extensions → ... → Install from VSIX**, and run **CodeImmunity: Setup** from the Command Palette.

## Try it
Open `examples/inventory.py`, press `Shift+F9`, click **Solve**, read the diff and apply it.

## Folders
- `extension/` the VS Code extension
- `prototype/` the first version: command line and web dashboard (`python app.py`)
- `examples/` buggy files for demos

## Trust and safety
- AI-written code is tested in Docker with no network.
- New fixes need your approval. A remembered fix is applied again only for identical function code.
- Code stays on your machine with a local Ollama model.

## Limitations
This is a prototype for Python. Files under test must run on their own (standard library only). "Solved" means the file no longer crashes, not that the output is correct, so read every diff.

## Built with
Python, JavaScript, VS Code API, Ollama, Docker, pytest. Built with AI assistance.
