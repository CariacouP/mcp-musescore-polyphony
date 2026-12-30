# MuseScore MCP Server (Polyphony & LilyPond)

[![CI](https://github.com/CariacouP/mcp-musescore-polyphony/actions/workflows/ci.yml/badge.svg)](https://github.com/CariacouP/mcp-musescore-polyphony/actions/workflows/ci.yml)
[![GitHub stars](https://img.shields.io/github/stars/CariacouP/mcp-musescore-polyphony?style=social)](https://github.com/CariacouP/mcp-musescore-polyphony)
[![GitHub forks](https://img.shields.io/github/forks/CariacouP/mcp-musescore-polyphony?style=social)](https://github.com/CariacouP/mcp-musescore-polyphony/network/members)
[![GitHub license](https://img.shields.io/github/license/CariacouP/mcp-musescore-polyphony)](https://github.com/CariacouP/mcp-musescore-polyphony/blob/main/LICENSE)
[![Python Version](https://img.shields.io/badge/python-3.12%2B-blue)](https://www.python.org/)

A Model Context Protocol (MCP) server that provides programmatic control over MuseScore via a WebSocket plugin, featuring automatic multi-voice LilyPond translation, choral harmony analysis, and persistent per-score memory. This allows AI assistants like Claude to read, analyze, and compose polyphonic music directly in MuseScore.

![Demo GIF](./assets/mcp-muse.gif)

## What Makes This Server Different

Standard MuseScore bridges send raw nested JSON dumps that cause LLMs to lose rhythmic alignment on polyphonic scores. This server adds a full musical translation and analysis layer:

| Capability | Raw JSON Bridge | MuseScore MCP (Polyphony & LilyPond) |
| --- | --- | --- |
| **Score Reading** | Verbose JSON arrays | Clean multi-voice LilyPond (`\voiceOne`..`\voiceFour`) with automatic spacer padding (`s4.`) |
| **Polyphonic Writing** | Single-note cursor calls | Batch compilation from LilyPond syntax (`write_lilypond`) with auto-measure append |
| **Harmony & Choral QA** | None | `check_harmony_rules` + `simulate_harmony_changes` (severity levels, modulations, vocal ergonomics) |
| **Session Continuity** | Stateless | Persistent `<score>.memory.md` storing review passes, tonalities, and composer-accepted licences |
| **Voice MP3 Export** | Staff-only manual export | Non-destructive `export_voice_audio` (solo or highlight/focus mix) even on 2-staff SATB short scores |

## Prerequisites

- MuseScore 3.x or 4.x
- Python 3.12+
- `ffmpeg` (optional, required only for `highlight` / focus voice MP3 mixing)
- Claude Desktop or compatible MCP client

## Setup

### 1. Install the MuseScore Plugin

First, save the QML plugin code to your MuseScore plugins directory:

**macOS**: `~/Documents/MuseScore4/Plugins/musescore-mcp-websocket.qml`
**Windows**: `%USERPROFILE%\Documents\MuseScore4\Plugins\musescore-mcp-websocket.qml`
**Linux**: `~/Documents/MuseScore4/Plugins/musescore-mcp-websocket.qml`

### 2. Enable the Plugin in MuseScore

1. Open MuseScore
2. Go to **Plugins → Plugin Manager**
3. Find "MuseScore API Server" and check the box to enable it
4. Click **OK**

### 3. Install & Configure the MCP Server

#### Option A: Quick Start with `uvx` (No manual clone required)

Add to your Claude Desktop configuration file (`~/Library/Application Support/Claude/claude_desktop_config.json` on macOS, `%APPDATA%\Claude\claude_desktop_config.json` on Windows):

```json
{
  "mcpServers": {
    "musescore": {
      "command": "uvx",
      "args": [
        "--from",
        "git+https://github.com/CariacouP/mcp-musescore-polyphony.git",
        "mcp-musescore-polyphony"
      ]
    }
  }
}
```

#### Option B: Local Development Setup

```bash
git clone https://github.com/CariacouP/mcp-musescore-polyphony.git
cd mcp-musescore-polyphony
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
pip install -e .
```

Copy `mcp_config.example.json` and update the paths in your Claude Desktop configuration file:

**macOS**: `~/Library/Application Support/Claude/claude_desktop_config.json`
**Windows**: `%APPDATA%\Claude\claude_desktop_config.json`

```json
{
  "mcpServers": {
    "musescore": {
      "command": "/path/to/your/project/.venv/bin/python",
      "args": [
        "/path/to/your/project/server.py"
      ]
    }
  }
}
```

**Note**: Update the paths to match your actual project location.

## Running the System

### Order of Operations

1. **Start MuseScore first** with a score open
2. **Run the MuseScore plugin**: Go to **Plugins → MuseScore API Server**
   - You should see console output: `"Starting MuseScore API Server on port 8765"`
3. **Then start the Python MCP server** or restart Claude Desktop

### Development and Testing

#### Running Automated Tests
Run the offline unit test suite covering LilyPond translation and polyphony:

```bash
python -m unittest discover -s tests -p "test_*.py"
```

#### MCP Development Tools
For development, use the MCP development tools:

```bash
# Install MCP dev tools
pip install mcp

# Test your server
mcp dev server.py

# Check connection status
mcp dev server.py --inspect
```

### Viewing Console Output

To see MuseScore plugin console output, run MuseScore from terminal:

**macOS**:
```bash
/Applications/MuseScore\ 4.app/Contents/MacOS/mscore
```

**Windows**:
```cmd
cd "C:\Program Files\MuseScore 4\bin"
MuseScore.exe
```

**Linux**:
```bash
musescore4
```

## Features

This MCP server provides comprehensive MuseScore control with built-in multi-voice LilyPond translation, harmony analysis, and persistent per-score memory.

### **Navigation & Cursor Control**
- `get_cursor_info()` - Get current cursor position and selection info
- `go_to_measure(measure)` - Navigate to specific measure
- `go_to_beginning_of_score()` / `go_to_final_measure()` - Navigate to start/end
- `next_element()` / `prev_element()` - Move cursor element by element
- `next_staff()` / `prev_staff()` - Move between staves
- `select_current_measure()` - Select entire current measure
- `select_custom_range(start_tick, end_tick, start_staff, end_staff)` - 🌟 Slicing tool to extract cross-measure, multi-staff phrasing perfectly!

### **Polyphony & LilyPond Integration**
- **Temporal Rhythm Padding**: Voices with gaps or rests automatically receive LilyPond spacer sequences (`s4.`) to hold their mathematical place accurately.
- **Concurrent Voice Rendering**: Full 4-voice (`\voiceOne`, `\voiceTwo`, etc.) arrays correctly structured and sharded per staff for advanced Agent processing.
- `write_lilypond(lilypond_code, ...)` - Compile LilyPond syntax directly into batched MuseScore polyphonic actions with automatic measure appending.

### **Note & Rest Creation**
- `add_note(pitch, duration, advance_cursor_after_action)` - Add notes with MIDI pitch
- `add_rest(duration, advance_cursor_after_action)` - Add rests
- `add_tuplet(duration, ratio, advance_cursor_after_action)` - Add tuplets (triplets, etc.)
- `clear_annotations(prefix="@")` - Remove LLM/review StaffText and SystemText annotations starting with `prefix`

### **Measure Management**
- `insert_measure()` - Insert measure at current position
- `append_measure(count)` - Add measures to end of score
- `delete_selection(measure)` - Delete current selection or specific measure

### **Lyrics & Text**
- `add_lyrics_to_current_note(text)` - Add lyrics to current note
- `add_lyrics(lyrics_list)` - Batch add lyrics to multiple notes
- `set_title(title)` - Set score title

### **Score Information & Analysis**
- `get_score()` - Get complete score analysis and structure in LilyPond format
- `check_harmony_rules(start_measure, end_measure, key=None)` - Analyze score for harmony, choral ergonomics, and voice-leading errors, categorized by severity (`[🔴 CRITIQUE]`, `[🟠 AVERTISSEMENT]`, `[🟡 INFO]`), with automatic filtering of accepted licences.
- `simulate_harmony_changes(changes_json, ...)` - Simulate note edits in memory and re-run harmony checks before modifying the score.
- **MCP Prompt: `harmony_expert`** - Built-in LLM persona prompt that configures the AI to act as a contextual musical judge and filter weak-beat/passing-note false positives.
- `ping_musescore()` - Test connection to MuseScore
- `connect_to_musescore()` - Establish WebSocket connection

### **Persistent Score Memory (`.memory.md`)**
- `read_score_memory()` - Load saved review passes, tonalities, and accepted harmony licences from `<score>.memory.md`.
- `accept_harmony_licence(...)` / `remove_harmony_licence(...)` - Persist or remove composer-approved harmonic licences so they are auto-filtered on future checks.
- `save_score_tonalities(keys)` - Persist validated modulation/tonality maps per measure range.
- `log_review_pass(measures, summary, notes)` - Record review progress and score state across sessions.

### **Voice-by-Voice MP3 Audio Export**
- `list_exportable_voices(score_path=None)` - Inspect the active (or specified) `.mscz` score and list its detected layout (`short_score_satb`, `open_score_satb`, or `custom`) and exportable voice presets.
- `export_voice_audio(targets="tutti", mode="solo", background_volume=0.25, output_dir=None, score_path=None, bitrate=192, sound_profile=None)` - Export non-destructive MP3 recordings to `<score_dir>/audio/` using MuseScore CLI on a temporary copy (never modifies the open score). Supports individual voices (`soprano`, `alto`, `tenor`, `basse`), groups (`femmes`, `hommes`, `tutti`, `all`), explicit `staff:N:voice:V` selectors, and `solo`, `highlight` (target voice forward + other voices attenuated via `ffmpeg`), or `both` modes.

### **Utilities**
- `undo()` - Undo last action
- `set_time_signature(numerator, denominator)` - Change time signature
- `processSequence(sequence)` - Execute multiple commands in batch

## Sample Music

Check out the `/examples` folder for sample MuseScore files demonstrating various musical styles:

- **Asian Instrumental** - Traditional Asian-inspired instrumental piece
- **String Quartet** - Classical string quartet arrangement

Each example includes:
- `.mscz` - MuseScore file (editable)
- `.pdf` - Sheet music
- `.mp3` - Audio preview

## Usage Examples

### Creating a Simple Melody

```python
# Set up the score
await set_title("My First Song")
await go_to_beginning_of_score()

# Add notes (MIDI pitch: 60=C, 62=D, 64=E, etc.)
await add_note(60, {"numerator": 1, "denominator": 4}, True)  # Quarter note C
await add_note(64, {"numerator": 1, "denominator": 4}, True)  # Quarter note E
await add_note(67, {"numerator": 1, "denominator": 4}, True)  # Quarter note G
await add_note(72, {"numerator": 1, "denominator": 2}, True)  # Half note C

# Add lyrics
await go_to_beginning_of_score()
await add_lyrics_to_current_note("Do")
await next_element()
await add_lyrics_to_current_note("Mi")
await next_element()
await add_lyrics_to_current_note("Sol")
await next_element()
await add_lyrics_to_current_note("Do")
```
### Batch Operations

```python
# Add multiple lyrics at once
await add_lyrics(["Twin-", "kle", "twin-", "kle", "lit-", "tle", "star"])

# Use sequence processing for complex operations
sequence = [
    {"action": "goToBeginningOfScore", "params": {}},
    {"action": "addNote", "params": {"pitch": 60, "duration": {"numerator": 1, "denominator": 4}, "advanceCursorAfterAction": True}},
    {"action": "addNote", "params": {"pitch": 64, "duration": {"numerator": 1, "denominator": 4}, "advanceCursorAfterAction": True}},
    {"action": "addRest", "params": {"duration": {"numerator": 1, "denominator": 4}, "advanceCursorAfterAction": True}}
]
await processSequence(sequence)
```


### Connection Issues
- **"Not connected to MuseScore"**: 
  - Ensure MuseScore is running with a score open
  - Run the MuseScore plugin (Plugins → MuseScore API Server)
  - Check that port 8765 isn't blocked by firewall

### Plugin Issues
- **Plugin not appearing**: Check the `.qml` file is in the correct plugins directory
- **Plugin won't enable**: Restart MuseScore after placing the plugin file
- **No console output**: Run MuseScore from terminal to see debug messages

### Python Server Issues
- **"No server object found"**: The server object must be named `mcp`, `server`, or `app` at module level
- **WebSocket errors**: Make sure MuseScore plugin is running before starting Python server
- **Connection timeout**: The MuseScore plugin must be actively running, not just enabled

### API Limitations
- **Lyrics**: Only first verse supported in MuseScore 3.x plugin API
- **Title setting**: Uses multiple fallback methods due to frame access limitations
- **Selection persistence**: Some operations may affect current selection

## File Structure

```
mcp-musescore-polyphony/
├── .github/workflows/ci.yml            # Automated tests and privacy hygiene checks
├── server.py                           # Python MCP server entry point
├── musescore-mcp-websocket.qml         # MuseScore plugin
├── pyproject.toml                      # Python packaging metadata
├── requirements.txt                    # Python dependencies
├── mcp_config.example.json             # Sample Claude Desktop MCP config
├── README.md
├── skills/                             # Custom agent skills
│   └── score_review/
│       └── SKILL.md
├── scripts/                            # Utility and integration scripts
│   ├── dump_score.py
│   ├── syntax_check.js
│   └── integration/                    # Manual WebSocket integration tests
│       ├── test_harmony.py
│       ├── test_ws.py
│       └── test_ws_raw.py
├── tests/                              # Automated unit tests
│   ├── fixtures/
│   │   └── score_dump.json
│   ├── test_audio_exporter.py
│   ├── test_choral_improvements.py
│   ├── test_lilypond_converter.py
│   ├── test_lilypond_writer.py
│   └── test_score_memory.py
└── src/                                # Source code modules
    ├── __init__.py
    ├── client/                         # WebSocket client functionality
    │   ├── __init__.py
    │   └── websocket_client.py
    ├── tools/                          # MCP tool implementations
    │   ├── __init__.py
    │   ├── analysis.py                 # Score analysis and harmony rules checking
    │   ├── audio_export.py             # Non-destructive voice-by-voice MP3 export tools
    │   ├── connection.py               # Connection management tools
    │   ├── memory.py                   # Persistent per-score .memory.md tools
    │   ├── navigation.py               # Score navigation tools
    │   ├── notes_measures.py           # Note, measure, and write_lilypond tools
    │   ├── sequences.py                # Batch operation tools
    │   ├── staff_instruments.py        # Staff and instrument tools
    │   └── time_tempo.py               # Timing and tempo tools
    ├── types/                          # Type definitions
    │   ├── __init__.py
    │   └── action_types.py             # WebSocket action type definitions
    └── utils/                          # LilyPond parsing, memory, and formatting
        ├── audio_exporter.py           # MSCZ XML voice filtering, MuseScore CLI & ffmpeg mixer
        ├── lilypond_converter.py       # Score JSON to LilyPond converter
        ├── lilypond_writer.py          # LilyPond syntax to MuseScore action compiler
        ├── measure_formatter.py        # Measure table and choral layout formatter
        ├── response_formatter.py       # LLM token-saving response formatter
        └── score_memory.py             # .memory.md serialization and licence matching
```

## MIDI Pitch Reference

Common MIDI pitch values for reference:
- **Middle C**: 60
- **C Major Scale**: 60, 62, 64, 65, 67, 69, 71, 72
- **Chromatic**: C=60, C#=61, D=62, D#=63, E=64, F=65, F#=66, G=67, G#=68, A=69, A#=70, B=71

## Duration Reference

Duration format: `{"numerator": int, "denominator": int}`
- **Whole note**: `{"numerator": 1, "denominator": 1}`
- **Half note**: `{"numerator": 1, "denominator": 2}`
- **Quarter note**: `{"numerator": 1, "denominator": 4}`
- **Eighth note**: `{"numerator": 1, "denominator": 8}`
- **Dotted quarter**: `{"numerator": 3, "denominator": 8}`

## Credits & License

Originally based on [ghchen99/mcp-musescore](https://github.com/ghchen99/mcp-musescore) by George Chen (MIT License).
Extended with LilyPond polyphony translation, choral harmony analysis, and persistent per-score memory by Luca Bankofski.

Licensed under the [MIT License](./LICENSE).
