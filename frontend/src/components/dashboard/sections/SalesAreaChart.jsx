import React from "react";
import {
  AreaChart,
  Area,
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
  CartesianGrid,
} from "recharts";

/**
 * The dashboard sales chart, split into its own chunk (loading-root
 * round): recharts + d3 + lodash were ~85% of the Home route chunk
 * (410KB raw), so the KPI cells could not paint until the chart library
 * had downloaded and parsed. Both sales-performance cards lazy-load
 * this; their headers/numbers render with the page and the chart fills
 * its fixed-height slot when the chunk lands.
 */
export default function SalesAreaChart({ data, gradientId, tooltip, primary = false }) {
  const color = primary ? "hsl(var(--primary))" : "#2563eb";
  return (
    <ResponsiveContainer width="100%" height="100%">
      <AreaChart data={data} margin={primary ? { top: 8, right: 8, left: 8, bottom: 0 } : { top: 10, right: 10, left: 0, bottom: 0 }}>
        <defs>
          <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
            <stop offset={primary ? "0%" : "5%"} stopColor={color} stopOpacity={primary ? 0.28 : 0.25} />
            <stop offset={primary ? "100%" : "95%"} stopColor={color} stopOpacity={0} />
          </linearGradient>
        </defs>
        {primary ? (
          <CartesianGrid stroke="hsl(var(--border))" strokeDasharray="3 3" vertical={false} />
        ) : (
          <CartesianGrid strokeDasharray="3 3" vertical={false} opacity={0.15} />
        )}
        <XAxis
          dataKey="label"
          axisLine={false}
          tickLine={false}
          minTickGap={28}
          interval="preserveStartEnd"
          tick={
            primary
              ? { fontSize: 11, fill: "hsl(var(--muted-foreground))" }
              : { fontSize: 11, fill: "currentColor", opacity: 0.5 }
          }
        />
        <YAxis
          domain={[0, "auto"]}
          tick={
            primary
              ? { fontSize: 11, fill: "hsl(var(--muted-foreground))" }
              : { fontSize: 11, fill: "currentColor", opacity: 0.5 }
          }
          axisLine={false}
          tickLine={false}
          width={44}
          tickFormatter={(v) => (v >= 1000 ? `${(v / 1000).toFixed(v % 1000 ? 1 : 0)}k` : `${v}`)}
        />
        <Tooltip
          content={tooltip}
          cursor={primary ? { stroke: "hsl(var(--border))", strokeWidth: 1 } : undefined}
        />
        <Area
          type="monotone"
          dataKey="revenue"
          stroke={color}
          strokeWidth={primary ? 2.5 : 2}
          dot={primary ? false : undefined}
          activeDot={primary ? { r: 4, strokeWidth: 0 } : undefined}
          fillOpacity={1}
          fill={`url(#${gradientId})`}
        />
      </AreaChart>
    </ResponsiveContainer>
  );
}
