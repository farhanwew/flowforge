import Editor from "react-simple-code-editor";
import Prism from "prismjs";
import "prismjs/components/prism-json";
import "prismjs/themes/prism.css";

interface CodeViewProps {
  value: string;
  onChange: (value: string) => void;
  readOnly?: boolean;
}

// The Visual <-> Code toggle's code-mode editor -- plain JSON, highlighted
// via prismjs. No live sync back into builder state here; the parent
// (WorkflowBuilderPage) only reads `value` when the user switches back to
// Visual mode, via dag-json.ts's parseDag. Parsing on every keystroke would
// mean every partially-typed edit briefly renders as an error or, worse,
// resets the canvas mid-type.
export function CodeView({ value, onChange, readOnly }: CodeViewProps) {
  return (
    <div className="h-full overflow-auto rounded-md border bg-muted font-mono text-xs">
      <Editor
        value={value}
        onValueChange={onChange}
        readOnly={readOnly}
        highlight={(code) => Prism.highlight(code, Prism.languages.json, "json")}
        padding={12}
        style={{ fontFamily: "inherit", fontSize: 12, minHeight: "100%" }}
      />
    </div>
  );
}
