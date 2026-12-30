import QtQuick 2.9
import MuseScore 3.0

MuseScore {
    id: root
    menuPath: "Plugins.MuseScore API Server"
    description: "Exposes MuseScore API via WebSocket (Clean Version)"
    version: "2.0"
    
    property var clientConnections: []
    property var selectionState: ({
        startStaff: 0,
        endStaff: 1,
        startTick: 0,
        elements: []
    })

    // ========================================
    // WEBSOCKET & MESSAGE PROCESSING
    // ========================================

    function processMessage(message, clientId) {
        console.log("Received message: " + message);
        try {
            var command = JSON.parse(message);
            var result = processCommand(command);
            api.websocketserver.send(clientId, JSON.stringify({
                status: "success",
                result: result
            }));
        } catch (e) {
            console.log("Error processing command: " + e.toString());
            api.websocketserver.send(clientId, JSON.stringify({
                status: "error",
                message: e.toString()
            }));
        }
    }

    function processCommand(command) {
        console.log("Processing command: " + command.action);
        
        switch(command.action) {
            // Core operations
            case "getScore":                return getScore(command.params);
            case "syncStateToSelection":    return syncStateToSelection();
            case "ping":                    return "pong";
            case "undo":                    return undo();
            case "goToBeginningOfScore":    return goToBeginningOfScore(command.params);
            case "processSequence":         return processSequence(command.params);
            case "testPolyphony":           return testPolyphony(command.params);

            // Navigation
            case "getCursorInfo":           return getCursorInfo(command.params);
            case "goToMeasure":             return goToMeasure(command.params);
            case "goToFinalMeasure":        return goToFinalMeasure(command.params);
            case "nextElement":             return nextElement(command.params);
            case "prevElement":             return prevElement(command.params);
            case "nextStaff":               return nextStaff(command.params);
            case "prevStaff":               return prevStaff(command.params);

            // Selection
            case "selectCurrentMeasure":    return selectCurrentMeasure(command.params);
            case "selectCustomRange":       return selectCustomRange(command.params);

            // Notes & Music
            case "addNote":                 return addNote(command.params);
            case "addRest":                 return addRest(command.params);
            case "addTuplet":               return addTuplet(command.params);
            case "addLyrics":               return addLyrics(command.params);

            // Measures
            case "appendMeasure":           return appendMeasure(command.params);
            case "insertMeasure":           return insertMeasure(command.params);
            case "deleteSelection":         return deleteSelection(command.params);
            case "clearAnnotations":        return clearAnnotations(command.params);
            case "exploreElements":         return exploreElements(command.params);

            // Staff & Instruments
            case "addInstrument":           return addInstrument(command.params);
            case "setStaffMute":            return setStaffMute(command.params);
            case "setInstrumentSound":      return setInstrumentSound(command.params);
            case "setTimeSignature":        return setTimeSignature(command.params);
            case "setTempo":                return setTempo(command.params);

            default:
                throw new Error("Unknown command: " + command.action);
        }
    }

    // ========================================
    // UTILITY FUNCTIONS
    // ========================================

    function validateParams(params, required) {
        var missing = [];
        for (var i = 0; i < required.length; i++) {
            if (params[required[i]] === undefined) {
                missing.push(required[i]);
            }
        }
        return missing.length > 0 ? { error: "Missing required parameters: " + missing.join(", ") } : { valid: true };
    }

    property bool isTransactionActive: false

    function executeWithUndo(operation) {
        if (!curScore) return { error: "No score open" };
        
        if (isTransactionActive) {
            return operation();
        }

        isTransactionActive = true;
        curScore.startCmd();
        try {
            var result = operation();
            curScore.endCmd();
            return result;
        } catch (e) {
            try { curScore.endCmd(true); } catch (rollbackErr) {}
            return { error: e.toString() };
        } finally {
            isTransactionActive = false;
        }
    }

    function getNoteName(note) {
        const noteNames = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];
        return noteNames[note % 12];
    }

    function getTpcName(tpc) {
        if (tpc === -1) return "Fbb";
        var tpcNames = [
            "Cbb", "Gbb", "Dbb", "Abb", "Ebb", "Bbb", "Fb",
            "Cb",  "Gb",  "Db",  "Ab",  "Eb",  "Bb",  "F",
            "C",   "G",   "D",   "A",   "E",   "B",   "F#",
            "C#",  "G#",  "D#",  "A#",  "E#",  "B#",  "F##",
            "C##", "G##", "D##", "A##", "E##", "B##", "F###"
        ];
        if (tpc >= 0 && tpc < tpcNames.length) {
            return tpcNames[tpc];
        }
        return "Unknown";
    }

    function getDurationName(duration) {
        const durationNames = ["LONG","BREVE","WHOLE","HALF","QUARTER","EIGHTH","16TH","32ND","64TH","128TH","256TH","512TH","1024TH","ZERO","MEASURE","INVALID"];
        return durationNames[duration] || "UNKNOWN";
    }

    /**
     * Calculates the starting tick of a given 1-based measure number
     * by walking actual MuseScore measures (safe for irregular measure lengths).
     */
    function getMeasureStartTick(measureNum) {
        if (!curScore) return 0;
        try {
            var cursor = curScore.newCursor();
            cursor.track = 0;
            cursor.rewind(0);
            for (var m = 1; m < measureNum; m++) {
                if (!cursor.nextMeasure()) break;
            }
            return cursor.tick;
        } catch (e) {
            return (measureNum - 1) * 1920;
        }
    }

    /**
     * Returns { startTick, endTick } for a 1-based measure number using real measure boundaries.
     */
    function getMeasureBounds(measureNum) {
        if (!curScore) return { startTick: 0, endTick: 0 };
        var cursor = curScore.newCursor();
        cursor.track = 0;
        cursor.rewind(0);
        for (var m = 1; m < measureNum; m++) {
            if (!cursor.nextMeasure()) break;
        }
        var startTick = cursor.tick;
        var endTick = startTick;
        if (cursor.nextMeasure()) {
            endTick = cursor.tick;
        } else if (curScore.lastSegment) {
            endTick = curScore.lastSegment.tick;
        }
        return { startTick: startTick, endTick: endTick };
    }

    /**
     * Creates and positions a MuseScore Cursor object at a specific staff, voice, and measure/tick.
     * 
     * Navigation Logic:
     * 1. Positions cursor on Voice 1 track FIRST (staff * 4) where score segments exist for all measures.
     * 2. Rewinds to target tick (startTick or measureStartTick).
     * 3. Switches cursor.voice and cursor.track to target voice (0-3) and staff (0-1) at target tick.
     */
    function createCursor(params) {
        if (!curScore) throw new Error("No score open");
        
        if (!params || Object.keys(params).length === 0) {
            params = selectionState;
        }
        
        var cursor = curScore.newCursor();
        cursor.inputStateMode = Cursor.INPUT_STATE_SYNC_WITH_SCORE;
        
        var staff = (params.staffIdx !== undefined) ? params.staffIdx : ((params.staff_idx !== undefined) ? params.staff_idx : ((params.startStaff !== undefined) ? params.startStaff : 0));
        var voice = (params.voice !== undefined) ? params.voice : 0;
        var targetTrack = staff * 4 + voice;
        
        var targetTick = 0;
        if (params.startTick !== undefined) {
            targetTick = params.startTick;
        } else if (params.measure !== undefined || params.measureNum !== undefined) {
            targetTick = getMeasureStartTick(params.measure || params.measureNum || 1);
        } else if (selectionState && selectionState.startTick !== undefined) {
            targetTick = selectionState.startTick;
        }

        var voice1Track = staff * 4;

        // 1. Position on Voice 1 track FIRST (where segments exist for all measures)
        cursor.track = voice1Track;
        cursor.rewind(0);
        if (targetTick > 0) {
            try {
                cursor.rewindToTick(targetTick);
            } catch (e) {
                while (cursor.tick < targetTick && cursor.next()) {}
            }
        }

        // 2. NOW switch to target voice and track at target tick
        cursor.staffIdx = staff;
        cursor.voice = voice;
        cursor.track = targetTrack;
        
        if (curScore.inputState) {
            try { curScore.inputState.staffIdx = staff; } catch(e) {}
            try { curScore.inputState.voice = voice; } catch(e) {}
            try { curScore.inputState.track = targetTrack; } catch(e) {}
        }
        
        // 4. Set duration
        if (params.duration) {
            cursor.setDuration(params.duration.numerator || 1, params.duration.denominator || 4);
        }
        
        return cursor;
    }

    function initCursorState() {
        if (!curScore) return "No score open";
        
        return executeWithUndo(function() {
            var cursor = curScore.newCursor();
            cursor.rewind(0);

            var startTick = cursor.tick;
            cursor.next();
            var endTick = cursor.tick;
            var element = cursor.element;

            selectionState = {
                startStaff: cursor.staffIdx,
                endStaff: cursor.staffIdx + 1,
                startTick: startTick,
                elements: element ? [processElement(element)] : []
            };
            
            curScore.selection.clear();
            curScore.selection.selectRange(startTick, endTick, 0, 0);
            
            return "Initialized at " + [startTick, endTick, 0, 0].join(',');
        });
    }

    // ========================================
    // ELEMENT PROCESSING
    // ========================================

    function processElement(element) {
        if (!element) return null;
        var validTypes = ["Chord", "Rest", "TimeSig", "KeySig", "Dynamic", "StaffText", "SystemText"];
        if (validTypes.indexOf(element.name) === -1) return null;

        var base = {
            name: element.name,
            type: element.type || "UnknownType",
            durationTicks: element.actualDuration ? element.actualDuration.ticks : 0,
            isTie: element.tieForward ? true : false,
            isTuplet: element.tuplet ? true : false
        };

        if (element.name === "TimeSig") {
            if (element.timesig) base.timesig = element.timesig.numerator + "/" + element.timesig.denominator;
            else if (element.sig) base.timesig = element.sig;
        } else if (element.name === "KeySig") {
            base.key = element.keySignature !== undefined ? element.keySignature : (element.sig !== undefined ? element.sig : element.key);
        } else if (element.name === "Dynamic") {
            base.dynamicType = element.dynamicType || element.text;
        } else if (element.name === "StaffText" || element.name === "SystemText") {
            base.text = element.text;
        }

        if (element.name === "Chord") {
            base.notes = [];
            var notesObj = element.notes || {};
            var keys = Object.keys(notesObj);
            for (var k = 0; k < keys.length; k++) {
                var note = notesObj[keys[k]];
                base.notes.push({
                    pitchMidi: note.pitch,
                    tpc: note.tpc,
                    pitchName: getTpcName(note.tpc)
                });
            }
            base.lyrics = [];
            if (element.lyrics) {
                var lyrKeys = Object.keys(element.lyrics);
                for (var l = 0; l < lyrKeys.length; l++) {
                    var lyrEl = element.lyrics[lyrKeys[l]];
                    if (lyrEl && lyrEl.text) {
                        base.lyrics.push(lyrEl.text);
                    }
                }
            }
        }
                
        return base;
    }

    // ========================================
    // CORE OPERATIONS
    // ========================================

    function getScoreStateFingerprint() {
        if (!curScore) return "";
        var parts = [String(curScore.nmeasures), String(curScore.nstaves)];
        try {
            var lastTick = curScore.lastSegment ? curScore.lastSegment.tick : 0;
            parts.push(String(lastTick));
            var fpCursor = curScore.newCursor();
            fpCursor.track = 0;
            fpCursor.rewind(0);
            var seg = fpCursor.segment;
            var count = 0;
            while (seg) {
                var sig = seg.tick + ":";
                for (var t = 0; t < curScore.nstaves * 4; t++) {
                    var el = seg.elementAt(t);
                    if (el && (el.name === "Chord" || el.name === "Rest")) {
                        var dur = el.actualDuration ? el.actualDuration.ticks : 0;
                        sig += t + el.name[0] + dur;
                        if (el.name === "Chord" && el.notes) {
                            var keys = Object.keys(el.notes);
                            for (var k = 0; k < keys.length; k++) {
                                sig += "." + el.notes[keys[k]].pitch;
                            }
                        }
                        sig += ",";
                    }
                }
                parts.push(sig);
                count++;
                var nextSeg = seg.next;
                if (!nextSeg || nextSeg === seg || count > 20000) break;
                seg = nextSeg;
            }
        } catch (e) {}
        return parts.join("|");
    }

    function undo() {
        if (!curScore) return { error: "No score open" };
        if (isTransactionActive) {
            return { success: false, error: "Cannot undo while a transaction is active" };
        }
        try {
            var beforeFp = getScoreStateFingerprint();
            if (typeof curScore.undo === "function") {
                curScore.undo();
            } else if (typeof curScore.doCommand === "function") {
                curScore.doCommand("undo");
            } else {
                cmd("undo");
            }
            var afterFp = getScoreStateFingerprint();
            syncStateToSelection();
            if (beforeFp !== "" && beforeFp === afterFp) {
                return {
                    success: false,
                    error: "Undo command had no effect on score state (MuseScore 4 QML cmd('undo') limitation). Press Cmd+Z / Ctrl+Z directly in MuseScore to undo the batched transaction."
                };
            }
            return { success: true, message: "Undo executed" };
        } catch (e) {
            return { error: e.toString() };
        }
    }

    function goToBeginningOfScore(params) {
        var response = initCursorState();
        return { 
            success: true, 
            message: response, 
            currentSelection: selectionState,
            currentScore: params && (params.verbose !== "false" && params.verbose !== false) ? getScoreSummary() : null
        };
    }

    function processSequence(params) {
        if (!curScore) return { error: "No score open" };
        if (!params.sequence) return { error: "No sequence specified" };

        var validCommands = [
            "getScore", "addNote", "addRest", "addTuplet", "appendMeasure", "deleteSelection",
            "getCursorInfo", "goToMeasure", "nextElement", "prevElement", "nextStaff", "prevStaff",
            "selectCurrentMeasure", "processSequence", "insertMeasure", "goToFinalMeasure",
            "goToBeginningOfScore", "setTimeSignature", "addLyrics", "addInstrument",    
            "setStaffMute", "setInstrumentSound", "setTempo", "testPolyphony"
        ];

        return executeWithUndo(function() {
            for (var i = 0; i < params.sequence.length; i++) {
                var command = params.sequence[i];
                if (!validCommands.includes(command.action)) {
                    throw new Error("Invalid command: " + command.action);
                }
                processCommand(command);
            }
            return { success: true, message: "Sequence processed", currentSelection: selectionState };
        });
    }

    // ========================================
    // NAVIGATION FUNCTIONS
    // ========================================

    function syncStateToSelection() {
        if (!curScore) return { error: "No score open" };

        try {
            var selection = curScore.selection;
            var startSegment = selection.startSegment;
            var endSegment = selection.endSegment;

            if (startSegment && endSegment) {
                var cursor = createCursor({
                    startTick: startSegment.tick,
                    startStaff: selection.startStaff    
                });

                var elementsMap = {};
                for (var st = selection.startStaff; st < selection.endStaff; st++) {
                    elementsMap[`staff${st}`] = [];
                }

                var currentSegment = startSegment;
                while (currentSegment && currentSegment.tick < endSegment.tick) {
                    for (var s = selection.startStaff; s < selection.endStaff; s++) {
                        for (var v = 0; v < 4; v++) {
                            var track = s * 4 + v;
                            var el = currentSegment.elementAt(track);
                            if (el) {
                                var processed = processElement(el);
                                if (processed) {
                                    processed.voice = v;
                                    processed.startTick = currentSegment.tick;
                                    elementsMap[`staff${s}`].push(processed);
                                }
                            }
                        }
                    }
                    currentSegment = currentSegment.next;
                }

                selectionState = {
                    startStaff: selection.startStaff,
                    endStaff: selection.endStaff,
                    startTick: startSegment.tick,
                    elements: elementsMap,
                    totalDuration: endSegment.tick - startSegment.tick
                };
            } else {
                var c = createCursor();
                if (c && c.element) {
                    var elElement = processElement(c.element);
                    elElement.startTick = c.tick;
                    var sStart = selection.startStaff || 0;
                    var singleMap = {};
                    singleMap[`staff${sStart}`] = [elElement];
                    
                    selectionState = {
                        startStaff: sStart,
                        endStaff: sStart + 1,
                        startTick: c.tick,
                        elements: singleMap,
                        totalDuration: elElement.durationTicks
                    };
                } else {
                    return { error: "No valid selection or cursor elements found" };
                }
            }

            return { success: true, currentSelection: selectionState };
        } catch (e) {
            return { success: false, error: e.toString() };
        }
    }

    function getCursorInfo(params) {
        if (!curScore) return { error: "No score open" };
        
        syncStateToSelection();
        return { 
            success: true, 
            currentSelection: selectionState, 
            currentScore: params && (params.verbose !== "false" && params.verbose !== false) ? getScoreSummary() : null
        };
    }

    function goToMeasure(params) {
        var validation = validateParams(params, ["measure"]);
        if (!validation.valid) return validation;

        var score = getScoreSummary();
        if (score.error) return score;
        if (params.measure < 1 || params.measure > score.measures.length) {
            return { error: "Invalid measure number" };
        }
        var measureIdx = params.measure - 1;
        var measure = score.measures[measureIdx];
        var startTick = measure.startTick;
        var endTick = (measureIdx + 1 < score.measures.length)
            ? score.measures[measureIdx + 1].startTick
            : curScore.lastSegment.tick;

        curScore.selection.clear();
        curScore.selection.selectRange(startTick, endTick, 0, curScore.nstaves);

        var res = syncStateToSelection();
        if (res.error) return res;

        return {
            success: true,
            measure: params.measure,
            currentSelection: selectionState,
            currentScore: {
                title: score.title,
                scoreName: score.scoreName,
                filePath: score.filePath,
                dirty: score.dirty,
                numMeasures: score.numMeasures,
                staves: score.staves,
                measures: score.measures.map(function(m) {
                    return { measure: m.measure, startTick: m.startTick, durationTicks: m.durationTicks };
                })
            }
        };
    }

    function nextElement(params) {
        return executeWithUndo(function() {
            syncStateToSelection();
            
            var cursor = createCursor({ 
                startTick: selectionState.startTick, 
                startStaff: selectionState.startStaff 
            });

            var numElements = params && params.numElements || 1;
            var success = true;
            for (var i = 0; i < numElements && success; i++) {
                success = cursor.next();
            }
            
            if (success) {
                var element = processElement(cursor.element);
                var startTick = cursor.tick;
                var staffIdx = cursor.staffIdx;
                
                // Check if we need to append a measure
                if (startTick + element.durationTicks >= curScore.lastSegment.tick) {
                    cmd("append-measure");
                }

                curScore.selection.clear();
                curScore.selection.selectRange(startTick, startTick + element.durationTicks, staffIdx, staffIdx + 1);

                selectionState = {
                    startStaff: staffIdx,
                    endStaff: staffIdx + 1,
                    startTick: startTick,
                    elements: [element],
                    totalDuration: element.durationTicks
                };
                
                return { success: true, currentSelection: selectionState };
            } else {
                return { success: false, message: "End of score reached" };
            }
        });
    }

    function prevElement(params) {
        return executeWithUndo(function() {
            syncStateToSelection();
            
            var cursor = createCursor({ 
                startTick: selectionState.startTick, 
                startStaff: selectionState.startStaff 
            });

            var endTick = cursor.tick;
            var numElements = params && params.numElements || 1;
            var success = true;
            
            for (var i = 0; i < numElements && success; i++) {
                success = cursor.prev();
            }

            if (success) {
                var element = processElement(cursor.element);
                var startTick = cursor.tick;
                var staffIdx = cursor.staffIdx;
                
                curScore.selection.clear();
                curScore.selection.selectRange(startTick, endTick, staffIdx, staffIdx + 1);

                selectionState = {
                    startStaff: staffIdx,
                    endStaff: staffIdx + 1,
                    startTick: startTick,
                    elements: [element],
                    totalDuration: endTick - startTick
                };
                
                return { success: true, currentSelection: selectionState };
            } else {
                return { success: false, message: "Beginning of score reached" };
            }
        });
    }

    function nextStaff(params) {
        return executeWithUndo(function() {
            syncStateToSelection();

            if (selectionState.endStaff >= curScore.nstaves) {
                return { success: false, message: "Already at last staff" };
            }

            var newStaff = selectionState.endStaff;
            var cursor = createCursor({ 
                startTick: selectionState.startTick, 
                startStaff: newStaff 
            });

            var element = processElement(cursor.element);
            
            curScore.selection.clear();
            curScore.selection.selectRange(
                selectionState.startTick, 
                selectionState.startTick + element.durationTicks, 
                newStaff, 
                newStaff + 1
            );

            selectionState = {
                startStaff: newStaff,
                endStaff: newStaff + 1,
                startTick: selectionState.startTick,
                elements: [element],
                totalDuration: element.durationTicks
            };

            return { success: true, currentSelection: selectionState };
        });
    }

    function prevStaff(params) {
        return executeWithUndo(function() {
            syncStateToSelection();

            if (selectionState.startStaff <= 0) {
                return { success: false, message: "Already at first staff" };
            }

            var newStaff = selectionState.startStaff - 1;
            var cursor = createCursor({ 
                startTick: selectionState.startTick, 
                startStaff: newStaff 
            });

            var element = processElement(cursor.element);
            
            curScore.selection.clear();
            curScore.selection.selectRange(
                selectionState.startTick, 
                selectionState.startTick + element.durationTicks, 
                newStaff, 
                newStaff + 1
            );

            selectionState = {
                startStaff: newStaff,
                endStaff: newStaff + 1,
                startTick: selectionState.startTick,
                elements: [element],
                totalDuration: element.durationTicks
            };

            return { success: true, currentSelection: selectionState };
        });
    }

    function goToFinalMeasure(params) {
        return executeWithUndo(function() {
            var cursor = createCursor({ startTick: 0 });
            var count = 0;
            var startTick = 0;

            while (cursor.nextMeasure()) {
                startTick = cursor.tick;
                count++;
            }

            if (count === 0) {
                return { success: false, message: "Already at the last measure" };
            }

            cursor.rewindToTick(startTick);
            cursor.next();
            var endTick = cursor.tick;
            var staffIdx = cursor.staffIdx;
            
            curScore.selection.clear();
            curScore.selection.selectRange(startTick, endTick, staffIdx, staffIdx + 1);
            
            selectionState = {
                startStaff: staffIdx,
                endStaff: staffIdx + 1,
                startTick: startTick,
                elements: [processElement(cursor.element)],
                totalDuration: endTick - startTick
            };

            return { success: true, currentSelection: selectionState };
        });
    }

    // ========================================
    // SELECTION FUNCTIONS
    // ========================================

    function selectCurrentMeasure() {
        return executeWithUndo(function() {
            var cursor = createCursor({ 
                startTick: selectionState.startTick || 0, 
                startStaff: selectionState.startStaff || 0 
            });

            var currTick = cursor.tick;
            var scoreSummary = getScoreSummary();

            var measureIdx = -1;
            for (var mCount = 0; mCount < scoreSummary.measures.length; mCount++) {
                if (scoreSummary.measures[mCount].startTick <= currTick) {
                    measureIdx = mCount;
                }
            }
            
            if (measureIdx < 0) return { error: "Invalid cursor position" };
            
            var measure = scoreSummary.measures[measureIdx];
            var startTick = measure.startTick;
            var endTick = (measureIdx + 1 < scoreSummary.measures.length) ? scoreSummary.measures[measureIdx + 1].startTick : curScore.lastSegment.tick;

            curScore.selection.clear();
            curScore.selection.selectRange(startTick, endTick, 0, curScore.nstaves);

            var res = syncStateToSelection();
            if (res.error) return res;
            
            return { success: true, message: `Selected measure ${measureIdx + 1}`, currentSelection: selectionState };
        });
    }

    function selectCustomRange(params) {
        var validation = validateParams(params, ["startTick", "endTick", "startStaff", "endStaff"]);
        if (!validation.valid) return validation;

        return executeWithUndo(function() {
            var startTick = params.startTick;
            var endTick = params.endTick;
            var startStaff = params.startStaff;
            var endStaff = params.endStaff;

            // Visual GUI snap
            curScore.selection.clear();
            curScore.selection.selectRange(startTick, endTick, startStaff, endStaff);

            var elementsMap = {};
            for (var st = startStaff; st <= endStaff; st++) {
                elementsMap[`staff${st}`] = [];
            }

            var c = createCursor({ startTick: 0, startStaff: startStaff });
            c.rewind(0);
            var currentSegment = c.segment;

            while (currentSegment && currentSegment.tick < startTick) {
                currentSegment = currentSegment.next;
            }

            while (currentSegment && currentSegment.tick < endTick) {
                for (var s = startStaff; s <= endStaff; s++) {
                    for (var v = 0; v < 4; v++) {
                        var track = s * 4 + v;
                        var el = currentSegment.elementAt(track);
                        if (el) {
                            var processed = processElement(el);
                            if (processed) {
                                processed.voice = v;
                                processed.startTick = currentSegment.tick;
                                elementsMap[`staff${s}`].push(processed);
                            }
                        }
                    }
                }
                currentSegment = currentSegment.next;
            }

            selectionState = {
                startStaff: startStaff,
                endStaff: endStaff,
                startTick: startTick,
                elements: elementsMap,
                totalDuration: endTick - startTick
            };

            return { success: true, message: "Custom range mapped", currentSelection: selectionState };
        });
    }

    // ========================================
    // NOTE & MUSIC OPERATIONS
    // ========================================

    function addNote(params) {
        var validation = validateParams(params, ["pitch", "duration", "advanceCursorAfterAction"]);
        if (!validation.valid) return validation;

        if (!params.duration.numerator || !params.duration.denominator) {
            return { error: "Duration must be specified as { numerator: int, denominator: int }" };
        }

        return executeWithUndo(function() {
            var staff = (params.staffIdx !== undefined) ? params.staffIdx : ((params.staff_idx !== undefined) ? params.staff_idx : ((params.startStaff !== undefined) ? params.startStaff : 0));
            var voice = (params.voice !== undefined) ? params.voice : 0;
            var measureNum = (params.measure !== undefined) ? params.measure : ((params.measureNum !== undefined) ? params.measureNum : 1);
            var targetTrack = staff * 4 + voice;

            var startTick = getMeasureStartTick(measureNum);
            if (params.startTick !== undefined) startTick = params.startTick;

            if (!isTransactionActive) {
                try {
                    curScore.selection.clear();
                    curScore.selection.selectRange(startTick, startTick + 480, staff, staff + 1);
                } catch(e) {}
            }

            var cursor = createCursor(params);
            cursor.staffIdx = staff;
            cursor.voice = voice;
            cursor.track = targetTrack;
            if (curScore.inputState) {
                try { curScore.inputState.staffIdx = staff; } catch(e) {}
                try { curScore.inputState.voice = voice; } catch(e) {}
                try { curScore.inputState.track = targetTrack; } catch(e) {}
            }
            cursor.setDuration(params.duration.numerator, params.duration.denominator);
            
            var el = cursor.element;
            var addToChord = (params.addToChord === true);
            cursor.addNote(params.pitch, addToChord);

            if (params.advanceCursorAfterAction) {
                cursor.next();
            }

            var element = processElement(cursor.element);
            var elemDuration = element ? (element.durationTicks || 480) : 480;
            var startTick = cursor.tick;
            var staffIdx = cursor.staffIdx;

            if (!isTransactionActive) {
                try {
                    curScore.selection.clear();
                    curScore.selection.selectRange(startTick, startTick + elemDuration, staffIdx, staffIdx + 1);
                } catch(e) {}
            }
            
            selectionState = {
                startStaff: staffIdx,
                endStaff: staffIdx + 1,
                startTick: startTick,
                elements: element ? [element] : [],
                totalDuration: elemDuration
            };

            return { 
                success: true, 
                message: "Note added pitch=" + params.pitch + " reqMeasure=" + measureNum + " reqStaff=" + staff + " reqVoice=" + voice + " startTick=" + startTick + " | actStaff=" + cursor.staffIdx + " actVoice=" + cursor.voice + " actTrack=" + cursor.track + " cursorTick=" + cursor.tick,
                currentSelection: selectionState
            };
        });
    }

    function addRest(params) {
        var validation = validateParams(params, ["duration", "advanceCursorAfterAction"]);
        if (!validation.valid) return validation;

        if (!params.duration.numerator || !params.duration.denominator) {
            return { error: "Duration must be specified as { numerator: int, denominator: int }" };
        }

        return executeWithUndo(function() {
            var hasExplicitPos = (params.startTick !== undefined || params.measure !== undefined || params.measureNum !== undefined);
            if (!hasExplicitPos && !isTransactionActive) {
                syncStateToSelection();
            }
            
            var cursor = createCursor(params);
            cursor.setDuration(params.duration.numerator, params.duration.denominator);
            cursor.addRest();

            if (!hasExplicitPos && selectionState && selectionState.startTick !== undefined) {
                cursor.rewindToTick(selectionState.startTick);
            }

            if (params.advanceCursorAfterAction) {
                cursor.next();
            }

            var element = processElement(cursor.element);
            var elemDuration = element ? (element.durationTicks || 480) : 480;
            var startTick = cursor.tick;
            var staffIdx = cursor.staffIdx;

            if (!isTransactionActive) {
                try {
                    curScore.selection.clear();
                    curScore.selection.selectRange(startTick, startTick + elemDuration, staffIdx, staffIdx + 1);
                } catch (e) {}
            }

            selectionState = {
                startStaff: staffIdx,
                endStaff: staffIdx + 1,
                startTick: startTick,
                elements: element ? [element] : [],
                totalDuration: elemDuration
            };

            return { success: true, message: "Rest added", currentSelection: selectionState };
        });
    }

    function addTuplet(params) {
        var validation = validateParams(params, ["ratio", "duration", "advanceCursorAfterAction"]);
        if (!validation.valid) return validation;

        if (!params.ratio.numerator || !params.ratio.denominator || 
            !params.duration.numerator || !params.duration.denominator) {
            return { error: "Ratio and duration must be specified as { numerator: int, denominator: int }" };
        }
        
        return executeWithUndo(function() {
            var cursor = createCursor(params);
            cursor.setDuration(params.duration.numerator, params.duration.denominator);
            
            var ratio = fraction(params.ratio.numerator, params.ratio.denominator);
            var duration = fraction(params.duration.numerator, params.duration.denominator);
            
            cursor.addTuplet(ratio, duration);
            cursor.next();

            if (params.advanceCursorAfterAction) {
                cursor.next();
            }

            var element = processElement(cursor.element);
            var startTick = cursor.tick;
            var staffIdx = cursor.staffIdx;

            selectionState = {
                startStaff: staffIdx,
                endStaff: staffIdx + 1,
                startTick: startTick,
                elements: [element],
                totalDuration: element.durationTicks
            };

            return { 
                success: true, 
                message: "Tuplet " + params.ratio.numerator + ":" + params.ratio.denominator + " added",
                currentSelection: selectionState
            };
        });
    }

    function addLyrics(params) {
        if (!params.lyrics || !Array.isArray(params.lyrics) || params.lyrics.length === 0) {
            return { error: "Lyrics must be specified as an array of strings" };
        }
        
        return executeWithUndo(function() {
            syncStateToSelection();
            
            var cursor = createCursor({ 
                startTick: selectionState.startTick, 
                startStaff: selectionState.startStaff 
            });
            
            var lyricsArray = params.lyrics.slice();
            var verse = params.verse || 0;
            var addedCount = 0;
            var skippedCount = 0;
            
            while (cursor.element && lyricsArray.length > 0) {
                var element = cursor.element;
                
                if (element.type === Element.CHORD || element.name === "Chord") {
                    var lyr = newElement(Element.LYRICS);
                    lyr.text = lyricsArray.shift();
                    lyr.verse = verse;
                    
                    cursor.add(lyr);
                    addedCount++;
                } else if (element.type === Element.REST || element.name === "Rest") {
                    skippedCount++;
                }
                
                if (!cursor.next()) break;
            }
            
            var finalElement = processElement(cursor.element) || (Array.isArray(selectionState.elements) ? selectionState.elements[0] : null);
            var finalTick = cursor.tick;
            var staffIdx = cursor.staffIdx;
            
            selectionState = {
                startStaff: staffIdx,
                endStaff: staffIdx + 1,
                startTick: finalTick,
                elements: [finalElement],
                totalDuration: finalElement.durationTicks || selectionState.totalDuration
            };
            
            curScore.selection.clear();
            curScore.selection.selectRange(finalTick, finalTick + (finalElement.durationTicks || 0), staffIdx, staffIdx + 1);
            
            var message = `Added ${addedCount} lyrics`;
            if (skippedCount > 0) message += `, skipped ${skippedCount} rests`;
            if (lyricsArray.length > 0) message += `, ${lyricsArray.length} lyrics remaining`;
            
            return { 
                success: true, 
                message: message,
                addedCount: addedCount,
                skippedCount: skippedCount,
                remainingLyrics: lyricsArray,
                currentSelection: selectionState
            };
        });
    }

    // ========================================
    // MEASURE OPERATIONS
    // ========================================

    function appendMeasure(params) {
        return executeWithUndo(function() {
            var count = params && params.count || 1;
            
            for (var i = 0; i < count; i++) {
                cmd("append-measure");
            }
            
            return { 
                success: true, 
                message: count + " measure(s) appended",
                currentSelection: selectionState
            };
        });
    }

    function insertMeasure(params) {
        return executeWithUndo(function() {
            cmd("insert-measure");
            syncStateToSelection();
            
            return { 
                success: true, 
                message: "Measure inserted",
                currentSelection: selectionState
            };
        });
    }

    function deleteSelection(params) {
        return executeWithUndo(function() {
            if (params && params.measure) {
                var bounds = getMeasureBounds(params.measure);
                try {
                    curScore.selection.clear();
                    curScore.selection.selectRange(bounds.startTick, bounds.endTick, 0, curScore.nstaves);
                } catch (e) {}
            }
            
            cmd("delete");
            
            return { 
                success: true, 
                message: "Selection deleted",
                currentSelection: selectionState
            };
        });
    }

    function clearAnnotations(params) {
        return executeWithUndo(function() {
            var prefix = params && params.prefix ? params.prefix : "//";
            var count = 0;
            
            var cursor = curScore.newCursor();
            cursor.rewind(0);
            
            while (cursor.segment) {
                var annots = cursor.segment.annotations;
                if (annots) {
                    // Workaround for MS4 QML arrays missing length property
                    var annotArray = [];
                    for (var i = 0; i < 20; i++) {
                        if (annots[i]) annotArray.push(annots[i]);
                        else break;
                    }
                    for (var j = annotArray.length - 1; j >= 0; j--) {
                        var annot = annotArray[j];
                        if (annot && (annot.name === "StaffText" || annot.name === "SystemText")) {
                            if (annot.text && annot.text.indexOf(prefix) === 0) {
                                removeElement(annot);
                                count++;
                            }
                        }
                    }
                }
                cursor.next();
            }
            
            return {
                success: true,
                message: "Deleted " + count + " annotation(s) starting with " + prefix
            };
        });
    }

    function exploreElements(params) {
        if (!curScore) return { error: "No score open" };
        var tree = [];
        var measure = curScore.firstMeasure;
        var mCount = 0;
        
        while (measure && mCount < 2) {
            mCount++;
            var mData = { tick: Number(measure.tick), segments: [] };
            
            var seg = measure.firstSegment;
            var sCount = 0;
            while (seg && sCount < 10) {
                sCount++;
                var sData = { type: Number(seg.segmentType), annotations: [], tracks: [] };
                
                try {
                    if (seg.annotations) {
                        for (var a = 0; a < 10; a++) {
                            var an = seg.annotations[a];
                            if (an) sData.annotations.push(String(an.name));
                        }
                    }
                } catch(e) {}
                
                for (var t = 0; t < curScore.nstaves * 4; t++) {
                    try {
                        var tr = seg.elementAt(t);
                        if (tr) sData.tracks.push(String(tr.name));
                    } catch(e) {}
                }
                
                mData.segments.push(sData);
                var nextSeg = seg.next;
                if (nextSeg === seg) break;
                seg = nextSeg;
            }
            
            tree.push(mData);
            var nextM = measure.nextMeasure;
            if (nextM === measure) break;
            measure = nextM;
        }
        return tree;
    }

    // ========================================
    // STAFF & INSTRUMENT OPERATIONS
    // ========================================

    function addInstrument(params) {
        var validation = validateParams(params, ["instrumentId"]);
        if (!validation.valid) return validation;
        
        return executeWithUndo(function() {
            curScore.appendPart(params.instrumentId);
            return { success: true, message: "Instrument " + params.instrumentId + " added" };
        });
    }

    function setStaffMute(params) {
        var validation = validateParams(params, ["staff"]);
        if (!validation.valid) return validation;
        
        return executeWithUndo(function() {
            var staff = curScore.staves && curScore.staves[params.staff] || 
                       (typeof curScore.staff === "function" ? curScore.staff(params.staff) : null);
            
            if (staff) {
                staff.invisible = Boolean(params.mute);
                return { success: true, message: "Staff " + (params.mute ? "muted" : "unmuted") };
            } else {
                return { error: "Staff not found" };
            }
        });
    }

    function setInstrumentSound(params) {
        var validation = validateParams(params, ["staff", "instrumentId"]);
        if (!validation.valid) return validation;
        
        return executeWithUndo(function() {
            cmd("instruments");
            return { success: true, message: "Instrument dialog opened, manual selection required" };
        });
    }

    function setTimeSignature(params) {
        var validation = validateParams(params, ["numerator", "denominator"]);
        if (!validation.valid) return validation;
        
        return executeWithUndo(function() {
            var cursor = createCursor();
            var currTick = cursor.tick;
            var currStaff = cursor.staffIdx;

            var ts = newElement(Element.TIMESIG);
            ts.timesig = fraction(params.numerator, params.denominator);
            cursor.add(ts);

            return { 
                success: true, 
                message: "Time signature set to " + params.numerator + "/" + params.denominator
            };
        });
    }

    function setTempo(params) {
        var validation = validateParams(params, ["bpm"]);
        if (!validation.valid) return validation;
        
        return executeWithUndo(function() {
            var cursor = createCursor();
            
            var tempo = newElement(Element.TEMPO_TEXT);
            tempo.tempo = params.bpm / 60.0;
            tempo.text = "♩ = " + params.bpm;
            
            cursor.add(tempo);
            
            return { success: true, message: "Tempo set to " + params.bpm + " BPM" };
        });
    }

    // ========================================
    // SCORE ANALYSIS
    // ========================================

    function getScore(params) {
        if (!curScore) return { error: "No score open" };
        
        try {
            return { success: true, analysis: getScoreSummary() };
        } catch (e) {
            return { error: e.toString() };
        }
    }

    function getScoreSummary() {
        if (!curScore) return { error: "No score open" };

        var safeTitle = "";
        var safeScoreName = "";
        var safeFilePath = "";
        var safeDirty = null;
        try { safeTitle = curScore.metaTag("workTitle") || curScore.title || ""; } catch (e) {}
        try { safeScoreName = curScore.scoreName || ""; } catch (e) {}
        try { safeFilePath = curScore.path || ""; } catch (e) {}
        try {
            if (typeof curScore.dirty !== "undefined") {
                safeDirty = Boolean(curScore.dirty);
            } else if (typeof curScore.isDirty !== "undefined") {
                safeDirty = Boolean(curScore.isDirty);
            }
        } catch (e) {}

        var score = {
            title: safeTitle,
            scoreName: safeScoreName,
            filePath: safeFilePath,
            dirty: safeDirty,
            readTimestamp: new Date().toISOString(),
            numMeasures: curScore.nmeasures,
            measures: [],
            staves: []
        };
        
        // Analyze staves directly from live curScore (no cache, no undo transaction)
        for (var i = 0; i < curScore.nstaves; i++) {
            var staff = curScore.staves && curScore.staves[i] || 
                       (typeof curScore.staff === "function" ? curScore.staff(i) : null);
            
            score.staves.push({
                name: `staff${i}`,
                shortName: staff ? staff.shortName : "",
                visible: staff ? !staff.invisible : true
            });
        }

        // Analyze measures using a fresh cursor on live curScore
        var cursor = curScore.newCursor();
        cursor.track = 0;
        cursor.rewind(0);
        var measureBoundaries = [];

        // Get measure boundaries
        for (var i = 0; i < curScore.nmeasures; i++) {
            var measure = {
                measure: i + 1, 
                startTick: cursor.tick,
                durationTicks: 0,
                numElements: 0, 
                elements: {}
            };

            for (var j = 0; j < curScore.nstaves; j++) {
                measure.elements[`staff${j}`] = [];
            }

            measureBoundaries.push(cursor.tick);
            score.measures.push(measure);
            cursor.nextMeasure();
        }

        // Compute exact measure durations from measure boundaries
        var lastTick = 0;
        try { lastTick = curScore.lastSegment ? curScore.lastSegment.tick : 0; } catch (e) {}
        for (var mIdx = 0; mIdx < score.measures.length; mIdx++) {
            if (mIdx + 1 < score.measures.length) {
                score.measures[mIdx].durationTicks = score.measures[mIdx + 1].startTick - score.measures[mIdx].startTick;
            } else if (lastTick > score.measures[mIdx].startTick) {
                score.measures[mIdx].durationTicks = lastTick - score.measures[mIdx].startTick;
            }
        }

        // Process elements for each staff
        for (var k = 0; k < curScore.nstaves; k++) {
            cursor.track = k * 4;
            cursor.rewind(0);
            var currentSegment = cursor.segment;

            while (currentSegment) {
                var measureIdx = -1;
                for (var bCount = 0; bCount < measureBoundaries.length; bCount++) {
                    if (measureBoundaries[bCount] <= currentSegment.tick) {
                        measureIdx = bCount;
                    }
                }
                if (measureIdx < 0) {
                    currentSegment = currentSegment.next;
                    continue;
                }

                // Extract annotations (like Dynamics, Text, Fermata)
                if (currentSegment.annotations) {
                    for (var a = 0; a < 20; a++) {
                        var annot = currentSegment.annotations[a];
                        if (!annot) break;
                        
                        var processedAnnot = processElement(annot);
                        if (processedAnnot) {
                            processedAnnot.startTick = currentSegment.tick;
                            processedAnnot.voice = 0; // Default voice for annotations
                            score.measures[measureIdx].elements[`staff${k}`].push(processedAnnot);
                        }
                    }
                }

                for (var v = 0; v < 4; v++) {
                    var track = k * 4 + v;
                    var el = currentSegment.elementAt(track);
                    if (el) {
                        score.measures[measureIdx].numElements++;
                        var processedElement = processElement(el);
                        if (processedElement) {
                            processedElement.startTick = currentSegment.tick;
                            processedElement.voice = v;
                            score.measures[measureIdx].elements[`staff${k}`].push(processedElement);
                        }
                    }
                }
                currentSegment = currentSegment.next;
            }
        }

        return score;
    }

    function testPolyphony(params) {
        if (!curScore) return { error: "No score open" };
        
        return executeWithUndo(function() {
            var targetMeasure = (params && params.measure) ? params.measure : 9;
            var mIdx = targetMeasure - 1;
            
            var cursor = curScore.newCursor();
            cursor.rewind(0);
            for (var m = 0; m < mIdx; m++) {
                if (!cursor.nextMeasure()) break;
            }
            var startTick = cursor.tick;
            
            var logs = [];
            logs.push("Target measure: " + targetMeasure + " startTick: " + startTick);
            
            // Note 1: Soprano (Staff 0, Voice 0, Pitch 66 = Fa#4, 1/2)
            cursor.rewindToTick(startTick);
            cursor.staffIdx = 0;
            cursor.voice = 0;
            cursor.track = 0;
            if (curScore.inputState) {
                try { curScore.inputState.staffIdx = 0; } catch(e) {}
                try { curScore.inputState.voice = 0; } catch(e) {}
                try { curScore.inputState.track = 0; } catch(e) {}
            }
            cursor.setDuration(1, 2);
            cursor.addNote(66, false);
            logs.push("Note 1 Soprano added -> tick: " + cursor.tick + " staff: " + cursor.staffIdx + " voice: " + cursor.voice + " track: " + cursor.track);
            
            // Note 2: Alto (Staff 0, Voice 1, Pitch 62 = Ré4, 1/2)
            cursor.rewindToTick(startTick);
            cursor.staffIdx = 0;
            cursor.voice = 1;
            cursor.track = 1;
            if (curScore.inputState) {
                try { curScore.inputState.staffIdx = 0; } catch(e) {}
                try { curScore.inputState.voice = 1; } catch(e) {}
                try { curScore.inputState.track = 1; } catch(e) {}
            }
            cursor.setDuration(1, 2);
            cursor.addNote(62, false);
            logs.push("Note 2 Alto added -> tick: " + cursor.tick + " staff: " + cursor.staffIdx + " voice: " + cursor.voice + " track: " + cursor.track);

            // Note 3: Tenor (Staff 1, Voice 0, Pitch 57 = La3, 1/2)
            cursor.rewindToTick(startTick);
            cursor.staffIdx = 1;
            cursor.voice = 0;
            cursor.track = 4;
            if (curScore.inputState) {
                try { curScore.inputState.staffIdx = 1; } catch(e) {}
                try { curScore.inputState.voice = 0; } catch(e) {}
                try { curScore.inputState.track = 4; } catch(e) {}
            }
            cursor.setDuration(1, 2);
            cursor.addNote(57, false);
            logs.push("Note 3 Tenor added -> tick: " + cursor.tick + " staff: " + cursor.staffIdx + " voice: " + cursor.voice + " track: " + cursor.track);

            // Note 4: Bass (Staff 1, Voice 1, Pitch 47 = Si2, 1/2)
            cursor.rewindToTick(startTick);
            cursor.staffIdx = 1;
            cursor.voice = 1;
            cursor.track = 5;
            if (curScore.inputState) {
                try { curScore.inputState.staffIdx = 1; } catch(e) {}
                try { curScore.inputState.voice = 1; } catch(e) {}
                try { curScore.inputState.track = 5; } catch(e) {}
            }
            cursor.setDuration(1, 2);
            cursor.addNote(47, false);
            logs.push("Note 4 Bass added -> tick: " + cursor.tick + " staff: " + cursor.staffIdx + " voice: " + cursor.voice + " track: " + cursor.track);
            
            return { success: true, logs: logs };
        });
    }

    // ========================================
    // INITIALIZATION
    // ========================================

    onRun: {
        console.log("Starting MuseScore API Server (Clean Version) on port 8765");
        
        api.websocketserver.listen(8765, function(clientId) {
            console.log("Client connected with ID: " + clientId);
            clientConnections.push(clientId);
            
            api.websocketserver.onMessage(clientId, function(message) {
                processMessage(message, clientId);
            });
        });
    
        if (curScore) {
            initCursorState();
        }
    }
}