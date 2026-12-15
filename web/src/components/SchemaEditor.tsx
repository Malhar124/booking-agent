// Monaco from the npm package, not the default CDN, so the demo works offline.
// Source: @monaco-editor/react README, "use monaco-editor as an npm package" (Vite variant).
// Worker paths follow the monaco-editor 0.58 exports map ("./*" -> "./esm/vs/*.js").
import Editor, { loader } from "@monaco-editor/react";
import * as monaco from "monaco-editor";
import editorWorker from "monaco-editor/editor/editor.worker?worker";
import jsonWorker from "monaco-editor/language/json/json.worker?worker";

// shortcut: bundles every Monaco language (4 MB chunk, loaded only on the Playground); import
// just the JSON contribution if first load time matters.
self.MonacoEnvironment = {
  getWorker: (_id: string, label: string) => (label === "json" ? new jsonWorker() : new editorWorker()),
};
loader.config({ monaco });

export default function SchemaEditor({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return (
    <div className="h-72 overflow-hidden rounded-md border border-input bg-card">
      <Editor
        language="json"
        value={value}
        onChange={(v) => onChange(v ?? "")}
        options={{
          ariaLabel: "Schema (JSON)",
          fontFamily: "'Atkinson Hyperlegible Mono Variable', ui-monospace, monospace",
          fontSize: 13,
          minimap: { enabled: false },
          scrollBeyondLastLine: false,
          tabSize: 2,
          renderLineHighlight: "none",
          overviewRulerLanes: 0,
        }}
      />
    </div>
  );
}
