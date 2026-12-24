export type DemoLanguage = "en" | "hi" | "hinglish";
export type DemoCitation = { title: string; url: string };
export type DemoReply = { text: string; citations: DemoCitation[] };

const responses: Record<DemoLanguage, string> = {
  en: "This is a synthetic chat preview. I cannot review your records or give personal health advice here. For urgent concerns, contact a qualified professional.",
  hi: "यह एक काल्पनिक चैट पूर्वावलोकन है। मैं यहाँ आपके रिकॉर्ड नहीं देख सकती या व्यक्तिगत स्वास्थ्य सलाह नहीं दे सकती। तत्काल चिंता के लिए योग्य चिकित्सक से संपर्क करें।",
  hinglish: "Yeh sirf synthetic chat preview hai. Main yahan aapke records nahi dekh sakti ya personal health advice nahi de sakti. Urgent concern ke liye qualified professional se baat karein.",
};

export function previewReply(language: DemoLanguage): DemoReply {
  return { text: responses[language], citations: [] };
}

export function delayedPreviewReply(language: DemoLanguage, signal: AbortSignal): Promise<DemoReply> {
  return new Promise((resolve, reject) => {
    if (signal.aborted) { reject(new DOMException("Aborted", "AbortError")); return; }
    const timer = setTimeout(() => { cleanup(); resolve(previewReply(language)); }, 350);
    const onAbort = () => { clearTimeout(timer); cleanup(); reject(new DOMException("Aborted", "AbortError")); };
    const cleanup = () => signal.removeEventListener("abort", onAbort);
    signal.addEventListener("abort", onAbort, { once: true });
  });
}
