# Fleet glossary

The words every fleet repo shares: one name per thing, in code, UI text, docs and issue titles. Read it, and the repo's own `GLOSSARY.md`, before naming anything. A repo glossary adds the app's own words and never defines one of these again.

This file is a vendored component (manifest key `fleet_glossary`): edit it in project-scaffolding only, then re-vendor it. Every casing of a term is the same term (`session host`, `session_host`, `SessionHost`, `SESSION_HOST`, `session-host`). A word under _Avoid_ is checked by the [glossary ratchet](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/ratchets/writing/glossary-ratchet.md). The format is in [glossary.md](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/repo-standards/glossary.md).

## Core

**Lane**: One coding-agent session dispatched to work one issue, usually in its own worktree.\
_Avoid_: worker session, worker lane

**Gate**: A repo's full pre-ship check (tests, ratchets, browser suite). A change ships only on a pass.\
_Avoid_: verification gate, pre-ship gate, ship gate\
_Spellings_: verify-before-ship

**Chief**: The standing session that plans the queue, dispatches lanes, checks their work and talks to the owner from the Board.\
_Avoid_: orchestrator session, fleet chief

**Board**: The app-launcher page that shows the plan, the lanes, the questions for the owner and the chat with the chief.\
_Avoid_: Fleet Board, kanban board

**Owner check**: A step only the owner can do (try on a device, sign up, decide), recorded on the issue with a label so no lane starts or closes it without the owner.\
_Avoid_: owner gate

**Session host**: The background process that keeps terminal sessions alive behind a launcher (port 8446, 8466 for Lite).\
_Spellings_: session host, session_host, SessionHost, SESSION_HOST, session-host

**Tray**: An app's background launcher with its icon in the Windows tray; it starts, restarts and stops the app.\
_Spellings_: tray app

**Worktree**: A second checkout of a repo in a sibling folder, used so a lane never disturbs the primary checkout.

**Ratchet**: A gate check whose count of findings may only go down: new findings fail, and old ones are baselined until fixed.

## Machines and repos

**Primary checkout**: A repo's main folder, the one running apps are served from.\
_Avoid_: main checkout

**Satellite**: Another machine in the fleet that runs synced copies of some apps.\
_Avoid_: remote host, secondary machine

**Adopter**: A repo that copies (vendors) components from project-scaffolding.\
_Avoid_: derived project, consumer repo, consuming app

**Vendored component**: A file copied byte for byte from project-scaffolding into an adopter and never edited there.

**Owner**: The person who decides, validates and owns every repo.

**Hub**: local-llm-hub: the local service every app calls for models and transcription.

## Launchers

**Skill source**: One folder of skills a launcher lists, with the working folder its sessions start in.\
_Spellings_: skill sources
