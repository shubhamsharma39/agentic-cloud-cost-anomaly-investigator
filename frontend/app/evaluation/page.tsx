import type { Metadata } from "next";

import { PilotFigures, Report, RunEvaluation } from "@/components/evaluation";
import { PageHeader } from "@/components/page-header";
import { Section } from "@/components/section";
import { allow, get } from "@/lib/api";
import type { EvaluationData } from "@/lib/types";

export const metadata: Metadata = { title: "Evaluation" };

export default async function EvaluationPage() {
  const { permissions } = await allow("view");
  const { report, pilot, gemini } = await get<EvaluationData>("/api/evaluation");
  return (
    <div className="wrap pt-8 pb-24 sm:pt-12">
      <PageHeader title="Evaluation" action={permissions.includes("manage") && <RunEvaluation again={report !== null} />}>
        Runs the real agents on payments whose outcome is already known, then tries to break them.
      </PageHeader>
      {report ? (
        <Report report={report} />
      ) : (
        <p className="card p-7 text-[17px] text-mut">
          Nothing has been measured yet. Run the evaluation to score every decision, compare it with a simple retry, and attack
          the agents with nine kinds of bad input.
        </p>
      )}
      <Section title="In use here" note="Measured on this installation">
        <PilotFigures pilot={pilot} gemini={gemini} />
      </Section>
    </div>
  );
}
