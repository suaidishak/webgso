import { useEffect, useRef, useState } from "react";
import { api } from "./api";

const defaultBrands = new Map([
  ["bdws", { name: "Gading Kencana", logo: "/brand/plants/gading-kencana.png" }],
  ["kmls", { name: "Cypark", logo: "/brand/plants/cypark.png" }],
  ["mals", { name: "Malakoff", logo: "/brand/plants/malakoff.png" }],
]);
export function plantBrandName(mnemonic: string | undefined) {
  return mnemonic ? defaultBrands.get(mnemonic)?.name : undefined;
}

const formats = ["image/png", "image/jpeg", "image/webp"];
type Logo = { logo: string | null };

function usePlantLogo(mnemonic: string) {
  const [logo, setLogo] = useState<Logo | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    api<Logo>(`/plants/${encodeURIComponent(mnemonic)}/logo`, { cache: "no-store" })
      .then(result => { if (active) setLogo(result); })
      .catch((err: Error) => { if (active) setError(err.message); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [mnemonic]);
  return { logo, setLogo, loading, error, setError };
}

export function GsoMark() {
  return <img className="brand-mark" src="/brand/gso-mark.png" alt="" width={26} height={29} />;
}

export function PlantMark({ mnemonic }: { mnemonic: string }) {
  const { logo } = usePlantLogo(mnemonic);
  const fallback = defaultBrands.get(mnemonic);
  const src = logo?.logo ?? fallback?.logo;
  return src
    ? <img className="brand-mark brand-mark-plant" src={src} alt={logo?.logo ? "" : fallback?.name} height={30} />
    : <GsoMark />;
}

export function PlantLogoSettings({ mnemonic }: { mnemonic: string }) {
  const { logo, setLogo, loading, error, setError } = usePlantLogo(mnemonic);
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState("");
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState("");
  const upload = useRef<HTMLInputElement>(null);
  const fallback = defaultBrands.get(mnemonic);

  useEffect(() => {
    if (!file) { setPreview(""); return; }
    const src = URL.createObjectURL(file);
    setPreview(src);
    return () => URL.revokeObjectURL(src);
  }, [file]);

  const save = async (remove = false) => {
    if (!remove && !file) return;
    setError(""); setFeedback(""); setBusy(true);
    try {
      const result = await api<Logo>(`/admin/plants/${encodeURIComponent(mnemonic)}/logo`,
        remove ? { method: "DELETE" } : { method: "PUT", file: file ?? undefined });
      setLogo(result);
      setFile(null);
      if (upload.current) upload.current.value = "";
      setFeedback(remove ? "Custom logo removed." : "Logo saved.");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const src = preview || logo?.logo || fallback?.logo;
  return (
    <section className="plant-logo-settings" aria-label="Plant user logo">
      <h4>Plant user logo</h4>
      {src && <img className="plant-logo-preview" src={src} alt="Plant logo preview" />}
      <label className="field">Choose a logo (PNG, JPEG or WebP, up to 512 KB)
        <input ref={upload} type="file" accept={formats.join(",")} disabled={busy} onChange={e => {
          setError(""); setFeedback("");
          const next = e.currentTarget.files?.[0] ?? null;
          if (next && (!formats.includes(next.type) || next.size > 512 * 1024)) {
            setError("Choose a PNG, JPEG or WebP image up to 512 KB.");
            setFile(null);
            e.currentTarget.value = "";
          } else setFile(next);
        }} />
      </label>
      <div className="actions">
        <button type="button" className="ghost" disabled={loading || busy || !file} onClick={() => save()}>Save logo</button>
        {logo?.logo && <button type="button" className="ghost" disabled={busy} onClick={() => save(true)}>
          {fallback ? "Restore default logo" : "Remove custom logo"}
        </button>}
      </div>
      {feedback && <p className="small" role="status">{feedback}</p>}
      {error && <p className="error small" role="alert">{error}</p>}
    </section>
  );
}
