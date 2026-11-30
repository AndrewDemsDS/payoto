import React, { useContext } from "react";
import { Viewer } from "./Activity.jsx";

// "Bank-approved buyer": a big buyer the bank approved. Only e-cheques backed by one can be paid early by the bank.
// The letter grade is the bank's own rating: only the bank sees it. A company is told only whether its own
// customers are bank-approved, so it shows the badge when that is true and nothing otherwise (a missing
// key means "not yours to know", never "not approved" or "suspended").
export default function Trust({ org }) {
  const { isBank } = useContext(Viewer);
  if (!org || org.kind !== "buyer") return null;
  const approved = org.bank_approved ?? org.trusted;
  if (isBank) {
    if (org.programme_status === "SUSPENDED") return <span className="status bad">Suspended</span>;
    if (!approved) return <span className="status">Not approved by the bank</span>;
  } else if (approved !== true) return null;
  return <span className="status ok" title={`The bank approved ${org.name}. Early payment is priced on its risk.`}>Bank-approved buyer{isBank && org.grade ? ` · Grade ${org.grade}` : ""}</span>;
}
