"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import DemoLayout from "../demo-layout";
import { delayedPreviewReply, type DemoCitation, type DemoLanguage } from "../../lib/demo-chat";

type ChatMessage = { id: number; role: "user" | "assistant"; text: string; citations: DemoCitation[] };
import { publicPrototype } from "../../lib/prototype";

const suggestions = ["What can this preview do?", "How are my records protected?", "Where can I find my cycle history?"];

function ChatPreview() {
  const [language, setLanguage] = useState<DemoLanguage>("en");
  const [draft, setDraft] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [lastQuestion, setLastQuestion] = useState("");
  const request = useRef<AbortController | null>(null);
  const generation = useRef(0);
  const nextId = useRef(0);

  useEffect(() => () => { generation.current++; request.current?.abort(); }, []);

  async function ask(question: string, appendUser = true) {
    const clean = question.trim();
    if (!clean || clean.length > 500) { setError("Enter a question of up to 500 characters."); return; }
    request.current?.abort();
    const controller = new AbortController();
    const currentGeneration = ++generation.current;
    request.current = controller;
    setLoading(true); setError(""); setLastQuestion(clean); setDraft("");
    if (appendUser) setMessages(previous => [...previous, { id: ++nextId.current, role: "user", text: clean, citations: [] }]);
    try {
      const reply = await delayedPreviewReply(language, controller.signal);
      if (controller.signal.aborted || currentGeneration !== generation.current) return;
      setMessages(previous => [...previous, { id: ++nextId.current, role: "assistant", text: reply.text, citations: reply.citations }]);
    } catch {
      if (!controller.signal.aborted && currentGeneration === generation.current) setError("The preview did not respond. Try again.");
    } finally {
      if (request.current === controller) request.current = null;
      if (currentGeneration === generation.current) setLoading(false);
    }
  }

  function clear() {
    generation.current++;
    request.current?.abort(); request.current = null;
    setMessages([]); setDraft(""); setLastQuestion(""); setError(""); setLoading(false);
  }

  function submit(event: FormEvent<HTMLFormElement>) { event.preventDefault(); void ask(draft); }

  return <section className="panel chat-panel" aria-label="Synthetic chat preview">
    <p className="demo-banner"><strong>Experimental interface · synthetic replies.</strong> No records, memory, medical sources or live AI are connected. Nothing is saved after leaving this page.</p>
    <div className="chat-toolbar"><label htmlFor="chat-language">Reply language</label><select id="chat-language" value={language} onChange={event => setLanguage(event.target.value as DemoLanguage)}><option value="en">English</option><option value="hi">हिन्दी</option><option value="hinglish">Hinglish</option></select><button type="button" className="button button-outline" onClick={clear}>Clear conversation</button></div>
    <div className="chat-thread" role="log" aria-live="polite" aria-label="Conversation preview">
      {messages.length === 0 && <div className="empty-state"><span aria-hidden="true">✦</span><h2>Start a conversation preview</h2><p>Try a suggested question. Replies are fixed, synthetic demonstrations.</p></div>}
      {messages.map(item => <article key={item.id} className={`chat-bubble ${item.role}`}><strong>{item.role === "user" ? "You" : "Sakhi demo"}</strong><p>{item.text}</p>{item.role === "assistant" && <div className="chat-citations"><span>Sources</span>{item.citations.length ? <ul>{item.citations.map(citation => <li key={citation.url}><a href={citation.url} target="_blank" rel="noreferrer">{citation.title}</a></li>)}</ul> : <p>No citations are available in this synthetic preview.</p>}</div>}</article>)}
      {loading && <p role="status" className="chat-typing">Preparing a synthetic reply…</p>}
    </div>
    {error && <div role="alert" className="notice error">{error} {lastQuestion && <button type="button" className="text-button" onClick={() => void ask(lastQuestion, false)}>Retry</button>}</div>}
    <div className="chat-suggestions" aria-label="Suggested questions">{suggestions.map(question => <button type="button" key={question} disabled={loading} onClick={() => void ask(question)}>{question}</button>)}</div>
    {(publicPrototype || process.env.NEXT_PUBLIC_SAKHI_DEMO_MODE === "true") ? <p className="field-help">Choose a suggested question. Free-text messages are disabled in the synthetic demo.</p> : <form onSubmit={submit} className="chat-composer"><label htmlFor="chat-question">Your message</label><div><textarea id="chat-question" value={draft} onChange={event => setDraft(event.target.value)} maxLength={500} rows={3} placeholder="Ask about this preview…" /><button className="button button-primary" disabled={loading || !draft.trim()}>Send</button></div><p className="field-help">Avoid entering personal health information. This page provides no diagnosis or personalized advice.</p></form>}
  </section>;
}

export default function ChatPage() {
  return <DemoLayout section="chat">{session => <ChatPreview key={session.user.id} />}</DemoLayout>;
}
