import { useState } from "react";
import { Link } from "wouter";
import { useQuery } from "@tanstack/react-query";
import { motion } from "framer-motion";
import { ArrowUpRight } from "lucide-react";
import { Footer, ProviderDialog } from "@/components/VeritasShell";
import { getProviders } from "@/lib/python-api";

export default function About() {
  const [settings, setSettings] = useState(false);
  const { data: providers } = useQuery({
    queryKey: ["providers"],
    queryFn: getProviders,
    staleTime: 60000,
  });
  return (
    <>
      <motion.main
        className="page-shell secondary-page about-page"
        initial={{ opacity: 0, y: 15 }}
        animate={{ opacity: 1, y: 0 }}
      >
        <div className="page-heading">
          <span className="eyebrow">OUR APPROACH</span>
          <h1>
            More understanding.
            <br />
            <span>Less taking sides.</span>
          </h1>
          <p>
            VERITAS is an invitation to pause before believing.
            <br />
            To look past the headline, and a little closer at the evidence.
          </p>
        </div>
        <div className="about-manifesto">
          <p>
            We don’t believe intelligence should think for you. We believe it
            should give you a better place to think from.
          </p>
          <span>CLARITY IS A PRACTICE. NOT A PROMISE.</span>
        </div>
        <div className="about-principles">
          {[
            {
              n: "01",
              title: "Evidence has a source.",
              text: "Research begins with discoverable references. Every source has a title, a link, and an explanation of how it relates to your question. Go to the original. Read it in context.",
            },
            {
              n: "02",
              title: "Nuance belongs in the answer.",
              text: "Supporting, contradicting, and inconclusive evidence can coexist. A report should tell you what is uncertain—not hide it beneath a confident sentence.",
            },
            {
              n: "03",
              title: "A score is not the truth.",
              text: "Our evidence assessment is an AI-generated heuristic, not a validated probability or scientific rating. Limited sources, missing context, and model mistakes can all affect it. For consequential decisions, consult original evidence and qualified experts.",
            },
            {
              n: "04",
              title: "Know what you’re sharing.",
              text: "Your question and supported attachment contents are sent to the selected AI provider. Completed reports are kept in the app’s managed database, scoped to a random key in your browser. There is no account sync. Avoid uploading sensitive information. Deleting a report removes it from your history.",
            },
          ].map(item => (
            <article key={item.n}>
              <span>{item.n}</span>
              <div>
                <h2>{item.title}</h2>
                <p>{item.text}</p>
              </div>
            </article>
          ))}
        </div>
        <aside className="about-limitations">
          <span className="eyebrow">THIS IS A FRESH START</span>
          <h2>Built honestly, from the ground up.</h2>
          <p>
            This app has no inherited VERITAS integrations. Available provider
            connections are shown in Intelligence settings. Local models require
            a configured server-side adapter. Text and image attachments are
            supported; PDF, audio, and video parsing are not yet included.
            Pasted links are treated as research leads, not full-page reading.
            Public-source discovery can miss relevant evidence or return only
            metadata and excerpts.
          </p>
          <button className="text-button" onClick={() => setSettings(true)}>
            See what’s connected
            <ArrowUpRight size={15} />
          </button>
        </aside>
        <div className="about-cta">
          <h2>Stay curious.</h2>
          <Link href="/" className="text-button">
            Begin an investigation
            <ArrowUpRight size={18} />
          </Link>
        </div>
      </motion.main>
      <Footer onSettings={() => setSettings(true)} />
      <ProviderDialog
        open={settings}
        onClose={() => setSettings(false)}
        providers={providers}
      />
    </>
  );
}
