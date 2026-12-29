import type { DiscoveredJob } from "@/lib/dashboard-api";

interface JobCardProps {
  job: DiscoveredJob;
  eligibility?: string | null;
  score?: number | null;
  inventoryStatus?: string;
}

function getSafeUrl(value: string) {
  try {
    const url = new URL(value);

    return ["http:", "https:"].includes(url.protocol)
      ? url.href
      : null;
  } catch {
    return null;
  }
}

export default function JobCard({
  job,
  eligibility,
  score,
  inventoryStatus,
}: JobCardProps) {
  const link = getSafeUrl(job.application_link);

  return (
    <article className="rounded-xl border p-4 space-y-3">
      <div>
        <h3 className="text-lg font-semibold">
          {job.title}
        </h3>

        <p>{job.company}</p>

        <p className="text-sm opacity-70">
          {job.location || "Location not specified"}
        </p>
      </div>

      <div className="flex flex-wrap gap-2 text-sm">
        <span className="rounded border px-2 py-1">
          {job.source}
        </span>

        {inventoryStatus && (
          <span className="rounded border px-2 py-1">
            {inventoryStatus}
          </span>
        )}

        {eligibility && (
          <span className="rounded border px-2 py-1">
            {eligibility.replaceAll("_", " ")}
          </span>
        )}

        {score != null && (
          <span className="rounded border px-2 py-1">
            Relevance: {score.toFixed(2)}
          </span>
        )}
      </div>

      {link && (
        <a
          href={link}
          target="_blank"
          rel="noopener noreferrer"
          className="text-blue-500 underline"
        >
          View original job posting
        </a>
      )}
    </article>
  );
}