// The code editor of an action (Python) and of a drawing (JavaScript): CodeMirror 6 with highlighting, ordinary editing and autocomplete.
// Built into nova/web/vendor/codemirror.js (scripts/codemirror/build.sh); the page asks for it as window.NovaCodeMirror.
import {EditorState, StateEffect, StateField, RangeSetBuilder} from "@codemirror/state";
import {EditorView, Decoration, keymap, lineNumbers, highlightActiveLine, highlightActiveLineGutter,
        drawSelection} from "@codemirror/view";
import {defaultKeymap, history, historyKeymap, indentWithTab} from "@codemirror/commands";
import {syntaxHighlighting, defaultHighlightStyle, indentOnInput, indentUnit, bracketMatching} from "@codemirror/language";
import {autocompletion, completeFromList, closeBrackets, closeBracketsKeymap, completionKeymap} from "@codemirror/autocomplete";
import {python, localCompletionSource, globalCompletion} from "@codemirror/lang-python";
import {javascript, localCompletionSource as localNames, snippets} from "@codemirror/lang-javascript";

// opts.language: what is written, and the names offered as it is
const LANGUAGES = {
  python: () => ({extensions: [python(), EditorState.tabSize.of(4)], names: [localCompletionSource, globalCompletion]}),
  javascript: () => ({extensions: [javascript(), EditorState.tabSize.of(2), indentUnit.of("  ")], names: [localNames, completeFromList(snippets)]}),
};

const setMarks = StateEffect.define();
const marksField = StateField.define({
  create: () => Decoration.none,
  update(marks, tr) {
    marks = marks.map(tr.changes);
    for (const e of tr.effects) if (e.is(setMarks)) {
      const b = new RangeSetBuilder(), seen = new Set();
      for (const m of e.value.slice().sort((x, y) => x.line - y.line)) {
        if (m.line < 1 || m.line > tr.state.doc.lines || seen.has(m.line)) continue;
        seen.add(m.line);
        b.add(tr.state.doc.line(m.line).from, tr.state.doc.line(m.line).from,
              Decoration.line({class: "cm-nova-mark", attributes: {title: String(m.message || "")}}));
      }
      marks = b.finish();
    }
    return marks;
  },
  provide: f => EditorView.decorations.from(f),
});

const theme = EditorView.theme({
  "&": {fontSize: "13px", border: "1px solid var(--line, #c8ccd0)", borderRadius: "6px", background: "var(--bg, #fff)",
        color: "var(--fg, #1c1f23)"},
  "&.cm-focused": {outline: "2px solid var(--accent, #3b6fd4)"},
  ".cm-scroller": {fontFamily: 'var(--mono, "IBM Plex Mono", ui-monospace, monospace)', minHeight: "320px", maxHeight: "70vh"},
  ".cm-gutters": {background: "transparent", border: "none", color: "var(--muted, #6b7178)"},
  ".cm-nova-mark": {background: "rgba(200, 40, 40, .16)", boxShadow: "inset 3px 0 0 #c82828"},
});

// words: a function returning [{label, type?, detail?}] (read when the person types), or an array of them.
function wordSource(words) {
  return context => {
    const m = context.matchBefore(/[A-Za-z_][A-Za-z0-9_]*/);
    if (!m && !context.explicit) return null;
    const list = (typeof words === "function" ? words() : words) || [];
    return {from: m ? m.from : context.pos, options: list.map(w => ({type: "variable", ...w})), validFor: /^[A-Za-z0-9_]*$/};
  };
}

function create(parent, opts) {
  opts = opts || {};
  const onChange = opts.onChange || (() => {}), language = (LANGUAGES[opts.language] || LANGUAGES.python)();
  const view = new EditorView({
    parent,
    state: EditorState.create({
      doc: opts.doc || "",
      extensions: [
        lineNumbers(), highlightActiveLineGutter(), highlightActiveLine(), drawSelection(), history(),
        indentOnInput(), bracketMatching(), closeBrackets(), syntaxHighlighting(defaultHighlightStyle, {fallback: true}),
        ...language.extensions, marksField, theme,
        autocompletion({override: [wordSource(opts.words), ...language.names]}),
        keymap.of([...closeBracketsKeymap, ...completionKeymap, ...defaultKeymap, ...historyKeymap, indentWithTab]),
        EditorView.contentAttributes.of({"aria-label": opts.label || "Code", spellcheck: "false"}),
        EditorView.updateListener.of(u => { if (u.docChanged) onChange(u.state.doc.toString()); }),
      ],
    }),
  });
  return {
    view,
    get: () => view.state.doc.toString(),
    set: text => view.dispatch({changes: {from: 0, to: view.state.doc.length, insert: text}}),
    // marks: [{line (1-based), message}]: the lines a check refused, in red, the message on hover; [] clears them
    mark: marks => view.dispatch({effects: setMarks.of(marks || [])}),
    focus: () => view.focus(),
    destroy: () => view.destroy(),
  };
}

window.NovaCodeMirror = {create};
