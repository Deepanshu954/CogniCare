import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { AdherenceGauge } from "@/components/caregiver/AdherenceGauge";
import { WeeklySummaryCard } from "@/components/caregiver/WeeklySummaryCard";
import type { Report } from "@/types";

describe("missing data", () => {
  it("shows a dash instead of a good-looking number", () => {
    render(<AdherenceGauge percentage={null} completed={0} total={0} />);
    expect(screen.getByText("–")).toBeDefined();
    expect(screen.queryByText("100%")).toBeNull();
  });

  it("keeps a real zero", () => {
    const report = {
      id: "r1",
      period_start: "2026-12-01",
      period_end: "2026-12-08",
      metrics_snapshot: { adherence_percentage: 0, cognitive_composite_score: null },
      ai_narrative_summary: "",
    } as unknown as Report;
    render(<WeeklySummaryCard report={report} onGenerateNew={() => {}} />);
    expect(screen.getByText("0%")).toBeDefined();
    expect(screen.queryByText("85/100")).toBeNull();
  });
});
