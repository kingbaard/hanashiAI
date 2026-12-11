"use client";

import { useEffect, useState } from "react";
import { api, errorMessage, type DictionaryProvenance } from "@/lib/api/client";

/** JMdict / EDRDG attribution, licence and the active release (FR-076, AT-11). */
export function DictionarySources() {
  const [version, setVersion] = useState<DictionaryProvenance | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    api
      .GET("/api/v1/dictionary/version")
      .then(({ data, error: failure }) => {
        if (cancelled) return;
        if (data) setVersion(data);
        else setError(errorMessage(failure, "Could not load the dictionary version."));
      })
      .catch(() => !cancelled && setError("Could not load the dictionary version."));
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <section className="panel stack" aria-labelledby="dictionary-h">
      <h2 id="dictionary-h">Dictionary</h2>
      <p>
        Dictionary entries come from <strong>JMdict</strong>, the Japanese-Multilingual Dictionary
        of the Electronic Dictionary Research and Development Group (EDRDG), stored on this server.
        Looking up a word never asks an AI model or a third-party website.
      </p>
      {error && <p role="alert">{error}</p>}
      {version && (
        <>
          {version.is_fixture && (
            <p role="note" className="warning">
              This server is running with test data, not JMdict: {version.name}.
            </p>
          )}
          <blockquote className="attribution">{version.attribution}</blockquote>
          <dl className="facts sources-facts">
            <dt>Dataset</dt>
            <dd>{version.name}</dd>
            <dt>Release</dt>
            <dd>{version.dataset_version}</dd>
            <dt>Licence</dt>
            <dd>
              {version.license_url ? (
                <a href={version.license_url}>{version.license_name}</a>
              ) : (
                version.license_name
              )}
            </dd>
            {version.upstream_url && (
              <>
                <dt>Project</dt>
                <dd>
                  <a href={version.upstream_url}>JMdict/EDICT Dictionary Project</a>
                </dd>
              </>
            )}
            {version.source_sha256 && (
              <>
                <dt>Source file SHA-256</dt>
                <dd>
                  <code>{version.source_sha256}</code>
                </dd>
              </>
            )}
          </dl>
        </>
      )}
    </section>
  );
}
