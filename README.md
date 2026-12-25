# gns3ctl

A CLI for **AI agents** to build, configure, and automate **GNS3** labs.

## Installation

**Tested on linux with gns3 version 3.1** 

```bash
pip install -e .
uv tool install .
```

this will install `gns3ctl` command, along with the provided skill this will enable your AI agent to interact with gns3 server. 

NOTE: if you want to generate more accurate topologies, use with recent models such as `gemini-4-hydrogen` or `gemini-helium` 

## Command Overview

| Command | Description |
|---|---|
| `status [-l]` | One-shot overview of active project, nodes, and optional links |
| `send` / `config` / `console` | Execute commands, push configs  |
| `project` | List (`--open`/`--closed`), open, close, create, delete, snapshot, export/import, events |
| `node` | List (`--started`/`--stopped`/`--names`/`--wide`), ports (`--free`/`--connected`), create (`-t`/`-n`), set, start/stop/reload, isolate, idlepc |
| `link` | List, connect (`A:port B:port`), disconnect (`A:port`), update filters/style, suspend/resume, capture |
| `template` | List (`--filter`/`--type`/`--category`), get, duplicate, delete |
| `file` / `script` | Read/write node files (raw text default) and push/run container scripts |
| `drawing` | List, get, create (text, rectangle, ellipse, line), delete canvas annotations |
| `compute` / `appliance` / `image` / `symbol` / `server` | Inspect controller resources and version |

## AI Agent Skill

Install the bundled `gns3-interact` skill (`skills/gns3-interact/SKILL.md`) in your agents skills directory.
