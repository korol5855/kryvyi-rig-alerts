# 18-group visual editor — rebuild specification

## Goal
Replace the experimental `appearance-lab.html` editor with a new isolated visual editor for the seven existing 18-group graph layouts. Do not patch or reuse the old editor logic.

## Existing graph layouts (from the production renderer)
1. Timeline / Шкала (`timeline`)
2. Outage intervals / Інтервали відключень (`intervals`)
3. Upcoming changes / Найближчі зміни (`upcoming`)
4. Heatmap / Теплова карта (`heatmap`)
5. Schedule by groups / Розклад по групах (`groups`)
6. DTEK 18 groups (`dtek18`)
7. Daily forecast 18 groups (`forecast18`)

The editor must allow switching among these seven layouts while keeping the current production renderer and publishing workflow untouched.

## Architecture decision
Use an established DOM visual-editor engine instead of implementing selection, component hierarchy, and style management from scratch:
- GrapesJS as the component/canvas/layer/style-management foundation.
- Interact.js for touch-friendly drag/resize gestures, snapping, and bounds.
- A KR Alerts-specific control panel and persistence layer around those libraries.

The first prototype must validate that the engine can load the real rendered graph markup and CSS without changing the graph's appearance. Do not proceed to a full UI until this proof works on mobile.

## Editing model
- The graph preview is the source of truth: what is visible in the editor is what PNG export must render.
- Every selectable DOM/SVG object must be addressable: group card, tile, text, digits, icon, border, background, legend, labels, and nested parts.
- Provide a component/layer tree so the user can select tiny or overlapping objects without tapping the wrong target.
- Selecting a child must not silently select its parent. Parent/child selection is explicit through the layer tree.
- Selection outlines and handles are editor-only and must never appear in exported PNG.
- Provide direct numeric fields as well as sliders for exact pixel values.
- Position X/Y, width/height, font size, padding, margin, border, radius, opacity, text, text color, background, and SVG fill/stroke are independent properties.
- Changing typography must not change a manually set box size. Changing box size must not alter text size. No automatic scaling, reflow, or linked dimensions unless the user explicitly enables a named constraint.
- Drag and resize must work with touch on Android Chrome and mouse on desktop. Add optional grid snapping and safe bounds; allow snapping to be disabled.
- Undo/redo, explicit save, reset-selected, and reset-template are required. Changing selection or layout must never discard pending edits.
- All edits are drafts until explicit save. Store per layout and per element; no write to production files, schedule data, or publishing endpoints.
- Support a clearly labeled scope choice when relevant: selected instance only, matching elements in this layout, or matching elements across all seven layouts. Default to selected instance only.
- The same control must never accidentally edit unrelated components because they share a broad CSS selector.

## Seven-layout and 18-group behavior
- Each of the seven layouts loads all 18 groups, using the real production markup/data renderer.
- Layout-specific elements remain editable; common components can optionally be edited through an explicit matching-elements scope.
- Switching layout preserves each layout's draft independently.
- The editor must not alter the website's existing view selector, group selection, schedule data, or Telegram publishing/share button.

## Delivery sequence
1. Freeze the previous editor branch as a rollback snapshot.
2. Build the new editor on a fresh feature branch from `main`.
3. Prototype GrapesJS + Interact.js against one real graph layout and verify selection, hierarchy, touch drag, resize, and isolated style changes.
4. Validate on Android Chrome before adding the remaining six layouts.
5. Add all seven layouts and per-layout draft persistence.
6. Verify PNG output matches the exact editor preview, with no editor handles or overlays.
7. Only after explicit approval, integrate the finished editor into admin. Never merge or deploy to production without approval.

## Acceptance tests
- Tap a tile's minute text: only the minute text is selected and editable.
- Select the containing tile from the layer tree: only that tile is selected.
- Move a selected item 1 px in X or Y: its position changes by exactly 1 px.
- Set width/height numerically: dimensions match the entered pixel values.
- Change font size after setting dimensions: dimensions remain unchanged.
- Change a tile background: text, adjacent tiles, and other groups remain unchanged in selected-instance mode.
- Switch layouts and return: each layout retains its own saved draft.
- Switch selection while controls contain unsaved changes: changes are retained.
- PNG export visually matches the saved editor canvas exactly.
- Publishing/share controls and production schedule state are unchanged.
