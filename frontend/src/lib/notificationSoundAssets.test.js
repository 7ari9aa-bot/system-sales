import { readFileSync, existsSync } from "node:fs";
import { describe, expect, it } from "vitest";
const dir = new URL("../assets/notification-sounds/", import.meta.url);
const manifest = JSON.parse(readFileSync(new URL("sounds.json", dir), "utf8"));
function wavStats(file) {
  const b = readFileSync(new URL(file, dir));
  const channels = b.readUInt16LE(22), rate = b.readUInt32LE(24), bits = b.readUInt16LE(34);
  let off = 12, data = null;
  while (off + 8 <= b.length) { const id=b.toString("ascii",off,off+4), size=b.readUInt32LE(off+4); if(id==="data") data=b.subarray(off+8,off+8+size); off += 8+size+(size%2); }
  let peak=0,sum=0,n=0; for(let i=0;i+1<data.length;i+=2){const v=data.readInt16LE(i)/32768;peak=Math.max(peak,Math.abs(v));sum+=v*v;n++;}
  return {channels,rate,bits,duration:data.length/(rate*channels*bits/8),peakDb:20*Math.log10(peak),rmsDb:10*Math.log10(sum/n),first:data.readInt16LE(0)/32768,last:data.readInt16LE(data.length-2)/32768};
}
describe("CC0 notification sound assets", () => {
  it("has eleven licensed tones with sources and all formats", () => {
    expect(manifest.tones).toHaveLength(11);
    for (const t of manifest.tones) {
      expect(t.licence).toMatch(/^CC0 1\.0/);
      expect(t.source).toContain("Openverse/Freesound");
      expect(t.source).toContain("https://freesound.org/");
      for (const ext of ["wav","mp3","ogg"]) { const f=new URL(`${t.id}.${ext}`,dir); expect(existsSync(f)).toBe(true); expect(readFileSync(f).length).toBeGreaterThan(1000); }
    }
  });
  it("every tone is under one second, mono 44.1kHz, peak-normalised", () => {
    for (const t of manifest.tones) {
      const s=wavStats(`${t.id}.wav`);
      expect(s).toMatchObject({channels:1,rate:44100,bits:16});
      expect(s.duration).toBeLessThan(1);
      expect(Math.abs(s.duration-t.duration_s)).toBeLessThan(0.01);
      expect(s.peakDb).toBeLessThanOrEqual(-1.9);
      expect(s.rmsDb).toBeGreaterThanOrEqual(-27);
      expect(s.rmsDb).toBeLessThanOrEqual(-17);
      expect(Math.abs(s.first)).toBeLessThan(0.05);
      expect(Math.abs(s.last)).toBeLessThan(0.05);
    }
  });
});
