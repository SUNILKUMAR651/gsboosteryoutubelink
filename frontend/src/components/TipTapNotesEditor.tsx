"use client";

import React, { useEffect, useState } from "react";
import { EditorContent, useEditor } from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import Highlight from "@tiptap/extension-highlight";
import Table from "@tiptap/extension-table";
import TableRow from "@tiptap/extension-table-row";
import TableCell from "@tiptap/extension-table-cell";
import TableHeader from "@tiptap/extension-table-header";
import {
  Bold,
  Code,
  Heading2,
  Highlighter,
  Italic,
  List,
  ListOrdered,
  Redo2,
  Save,
  Search,
  Table as TableIcon,
  Undo2,
} from "lucide-react";

interface TipTapNotesEditorProps {
  initialHtml: string;
  onSave: (html: string, summary: string) => Promise<void>;
  saving?: boolean;
}

export function TipTapNotesEditor({ initialHtml, onSave, saving = false }: TipTapNotesEditorProps) {
  const [findText, setFindText] = useState("");
  const [replaceText, setReplaceText] = useState("");
  const [showFind, setShowFind] = useState(false);
  const [dirty, setDirty] = useState(false);

  const editor = useEditor({
    extensions: [
      StarterKit,
      Highlight,
      Table.configure({ resizable: true }),
      TableRow,
      TableHeader,
      TableCell,
    ],
    content: initialHtml || "<p>No extracted content yet.</p>",
    immediatelyRender: false,
    onUpdate: () => {
      setDirty(true);
    },
  });

  useEffect(() => {
    if (editor && initialHtml && !dirty) {
      editor.commands.setContent(initialHtml);
    }
  }, [editor, initialHtml, dirty]);

  // Autosave debounce every 12 seconds when dirty
  useEffect(() => {
    if (!dirty || !editor) return;
    const timer = setTimeout(() => {
      onSave(editor.getHTML(), "Autosave draft").then(() => setDirty(false)).catch(() => {});
    }, 12000);
    return () => clearTimeout(timer);
  }, [dirty, editor, onSave]);

  if (!editor) return null;

  const handleFindReplace = () => {
    if (!findText) return;
    const currentHtml = editor.getHTML();
    const updated = currentHtml.split(findText).join(replaceText);
    editor.commands.setContent(updated);
    setDirty(true);
  };

  return (
    <div className="rounded-xl border border-[var(--bv-border)] bg-[var(--bv-surface)] shadow-sm">
      {/* Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--bv-border)] px-3 py-2">
        <div className="flex flex-wrap items-center gap-1">
          <button
            type="button"
            onClick={() => editor.chain().focus().toggleBold().run()}
            className={`rounded p-1.5 hover:bg-[var(--bv-surface-muted)] ${editor.isActive("bold") ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300" : ""}`}
            title="Bold"
          >
            <Bold className="h-4 w-4" />
          </button>
          <button
            type="button"
            onClick={() => editor.chain().focus().toggleItalic().run()}
            className={`rounded p-1.5 hover:bg-[var(--bv-surface-muted)] ${editor.isActive("italic") ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300" : ""}`}
            title="Italic"
          >
            <Italic className="h-4 w-4" />
          </button>
          <button
            type="button"
            onClick={() => editor.chain().focus().toggleHighlight().run()}
            className={`rounded p-1.5 hover:bg-[var(--bv-surface-muted)] ${editor.isActive("highlight") ? "bg-emerald-100 text-emerald-800" : ""}`}
            title="Highlight"
          >
            <Highlighter className="h-4 w-4" />
          </button>
          <button
            type="button"
            onClick={() => editor.chain().focus().toggleHeading({ level: 2 }).run()}
            className={`rounded p-1.5 hover:bg-[var(--bv-surface-muted)] ${editor.isActive("heading", { level: 2 }) ? "bg-emerald-100 text-emerald-800" : ""}`}
            title="Heading"
          >
            <Heading2 className="h-4 w-4" />
          </button>
          <button
            type="button"
            onClick={() => editor.chain().focus().toggleBulletList().run()}
            className="rounded p-1.5 hover:bg-[var(--bv-surface-muted)]"
            title="Bullet List"
          >
            <List className="h-4 w-4" />
          </button>
          <button
            type="button"
            onClick={() => editor.chain().focus().toggleOrderedList().run()}
            className="rounded p-1.5 hover:bg-[var(--bv-surface-muted)]"
            title="Ordered List"
          >
            <ListOrdered className="h-4 w-4" />
          </button>
          <button
            type="button"
            onClick={() => editor.chain().focus().toggleCodeBlock().run()}
            className="rounded p-1.5 hover:bg-[var(--bv-surface-muted)]"
            title="Code Block"
          >
            <Code className="h-4 w-4" />
          </button>
          <button
            type="button"
            onClick={() => editor.chain().focus().insertTable({ rows: 3, cols: 3, withHeaderRow: true }).run()}
            className="rounded p-1.5 hover:bg-[var(--bv-surface-muted)]"
            title="Insert Table"
          >
            <TableIcon className="h-4 w-4" />
          </button>
          <button
            type="button"
            onClick={() => editor.chain().focus().setHorizontalRule().run()}
            className="rounded px-2 py-1 text-xs font-medium hover:bg-[var(--bv-surface-muted)]"
            title="Insert Divider / Break"
          >
            Break
          </button>
          <span className="mx-1 h-4 w-px bg-[var(--bv-border)]" />
          <button
            type="button"
            onClick={() => editor.chain().focus().undo().run()}
            className="rounded p-1.5 hover:bg-[var(--bv-surface-muted)]"
            title="Undo"
          >
            <Undo2 className="h-4 w-4" />
          </button>
          <button
            type="button"
            onClick={() => editor.chain().focus().redo().run()}
            className="rounded p-1.5 hover:bg-[var(--bv-surface-muted)]"
            title="Redo"
          >
            <Redo2 className="h-4 w-4" />
          </button>
          <button
            type="button"
            onClick={() => setShowFind(!showFind)}
            className="rounded p-1.5 hover:bg-[var(--bv-surface-muted)]"
            title="Find & Replace"
          >
            <Search className="h-4 w-4" />
          </button>
        </div>

        <div className="flex items-center gap-2">
          <span className="text-xs text-[var(--bv-muted)]">
            {dirty ? "Unsaved changes" : "Saved"}
          </span>
          <button
            type="button"
            disabled={saving}
            onClick={() => onSave(editor.getHTML(), "Edited in TipTap workspace").then(() => setDirty(false))}
            className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-800 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-60"
          >
            <Save className="h-3.5 w-3.5" />
            {saving ? "Saving..." : "Save Version"}
          </button>
        </div>
      </div>

      {showFind && (
        <div className="flex flex-wrap items-center gap-2 border-b border-[var(--bv-border)] bg-[var(--bv-surface-muted)] px-3 py-2 text-xs">
          <input
            value={findText}
            onChange={(e) => setFindText(e.target.value)}
            placeholder="Find text..."
            className="rounded border border-[var(--bv-border)] bg-[var(--bv-surface)] px-2.5 py-1"
          />
          <input
            value={replaceText}
            onChange={(e) => setReplaceText(e.target.value)}
            placeholder="Replace with..."
            className="rounded border border-[var(--bv-border)] bg-[var(--bv-surface)] px-2.5 py-1"
          />
          <button
            type="button"
            onClick={handleFindReplace}
            className="rounded bg-emerald-700 px-2.5 py-1 font-semibold text-white"
          >
            Replace All
          </button>
        </div>
      )}

      <div className="p-5">
        <EditorContent editor={editor} className="prose max-w-none dark:prose-invert text-sm leading-relaxed" />
      </div>
    </div>
  );
}
