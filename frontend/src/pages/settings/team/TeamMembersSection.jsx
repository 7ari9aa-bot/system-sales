import React from "react";
import MembersSettings from "../MembersSettings";

/** The roster AND the invitations on one page: who is in the workspace, who is invited,
 * and the form that invites the next person.
 *
 * The markup lives in MembersSettings, which takes a ``view``. The merged page renders
 * view="all" — roster, invite form and pending list together — so there is one table
 * and one form to maintain rather than two pages that drift.
 */
export default function TeamMembersSection() {
  return <MembersSettings view="all" />;
}
