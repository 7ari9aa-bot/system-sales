import React from "react";
import Homepage from "./homepage/Homepage";

/**
 * لوحة تحكم تطبيق قطاع الملابس: مركز قيادة المحل لليوم الحالي
 * (صافي المبيعات، الوردية، الساعات، المقاسات، المستحقات، الوارد،
 * القنوات، المساعد وخط اليوم) من GET /analytics/homepage.
 * اختيار القطاع والبديل لغير الملابس يبقيان في pages/Home.jsx.
 */
export default function ApparelDashboard() {
  return (
    <div className="animate-fade-in flex min-h-0 flex-1 flex-col" data-testid="apparel-dashboard">
      <Homepage />
    </div>
  );
}
