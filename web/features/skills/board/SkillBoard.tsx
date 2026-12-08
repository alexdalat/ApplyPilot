"use client";

import { useEffect, useRef } from "react";
import { clamp, connectorPath, nearestByY, type Point } from "./wires";

// Connector ends stay this far inside a pane's top and bottom edges.
const EDGE = 6;
// Implied bullets attach near their first line instead of their vertical middle.
const IMPLIED_ANCHOR_OFFSET = 11;
const IMPLIED_DOTS_WIDTH = 34;
const MARK_GAP = 2;
const DOT_RADIUS = 2.5;
const COLOUR_CLASS = /^c\d$/;

const ids = (el: Element) => (el as HTMLElement).dataset.s?.split(" ") ?? [];
const mid = (r: DOMRect) => r.top + r.height / 2;

/** Hover and pin interaction plus the SVG connectors between JD and resume highlights. */
export function SkillBoard({ children }: { children: React.ReactNode }) {
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const root = rootRef.current;
    if (!root) throw new Error("SkillBoard root is not mounted");
    const board = root.querySelector<HTMLElement>(".board");
    const svg = root.querySelector<SVGSVGElement>("svg.wires");
    const jd = root.querySelector<HTMLElement>("#jd");
    const cv = root.querySelector<HTMLElement>("#resume");
    if (!board || !svg || !jd || !cv)
      throw new Error("skill board markup is incomplete");

    let active: string | null = null;
    let pinned: string | null = null;
    let queued = false;
    const colour: Record<string, string> = {};
    for (const chip of root.querySelectorAll<HTMLElement>(".chip[data-s]")) {
      const cls = [...chip.classList].find((k) => COLOUR_CLASS.test(k));
      if (cls) colour[chip.dataset.s as string] = cls;
    }

    const draw = () => {
      queued = false;
      const b = board.getBoundingClientRect();
      const J = jd.getBoundingClientRect();
      const R = cv.getBoundingClientRect();
      const x1 = J.right - b.left;
      const x2 = R.left - b.left;
      const jTop = J.top - b.top + EDGE;
      const jBot = J.bottom - b.top - EDGE;
      const rTop = R.top - b.top + EDGE;
      const rBot = R.bottom - b.top - EDGE;
      const anchors: Record<string, Point[]> = {};
      for (const mark of jd.querySelectorAll("mark[data-s]")) {
        const r = mark.getClientRects()[0];
        if (!r) continue;
        for (const s of ids(mark)) {
          anchors[s] ??= [];
          anchors[s].push({ x: r.right - b.left, y: mid(r) - b.top });
        }
      }
      let out = "";
      for (const target of cv.querySelectorAll("[data-s]")) {
        const r = target.getClientRects()[0];
        if (!r) continue;
        const implied = target.tagName === "LI";
        const ty = implied
          ? r.top - b.top + IMPLIED_ANCHOR_OFFSET
          : mid(r) - b.top;
        const tx = r.left - b.left;
        for (const s of ids(target)) {
          const list = anchors[s];
          if (!list || !colour[s]) continue;
          const a = nearestByY(list, ty);
          const v1 = a.y >= jTop && a.y <= jBot;
          const v2 = ty >= rTop && ty <= rBot;
          if (!v1 && !v2) continue;
          const y1 = clamp(a.y, jTop, jBot);
          const y2 = clamp(ty, rTop, rBot);
          const on = s === active ? " on" : "";
          const d = connectorPath(x1, y1, x2, y2);
          const cls = `${colour[s]}${on}${implied ? " dash" : ""}${v1 && v2 ? "" : " off"}`;
          out += `<path class="${cls}" d="${d}"/><circle class="${colour[s]}${on}" cx="${x1}" cy="${y1}" r="${DOT_RADIUS}"/><circle class="${colour[s]}${on}" cx="${x2}" cy="${y2}" r="${DOT_RADIUS}"/>`;
          if (on && v1)
            out += `<path class="lead ${colour[s]} on" d="M${a.x + MARK_GAP} ${a.y}H${x1}"/>`;
          if (on && v2)
            out += `<path class="lead ${colour[s]} on" d="M${x2} ${ty}H${tx - (implied ? IMPLIED_DOTS_WIDTH : MARK_GAP)}"/>`;
          out += `<path class="hit" data-s="${s}" d="${d}"/>`;
        }
      }
      svg.innerHTML = out;
    };
    const redraw = () => {
      if (!queued) {
        queued = true;
        requestAnimationFrame(draw);
      }
    };
    const setActive = (s: string | null) => {
      if (s === active) return;
      active = s;
      root.classList.toggle("focus", !!s);
      for (const el of root.querySelectorAll(".on")) el.classList.remove("on");
      if (s)
        for (const el of root.querySelectorAll(`[data-s~="${s}"]`))
          el.classList.add("on");
      draw();
    };
    const reveal = (s: string) => {
      // Stacked panes on a phone do not scroll themselves: bring the job description's first mention into view.
      if (jd.scrollHeight <= jd.clientHeight) {
        jd.querySelector(`[data-s~="${s}"]`)?.scrollIntoView({
          behavior: "smooth",
          block: "center",
        });
        return;
      }
      for (const pane of [jd, cv]) {
        const el = pane.querySelector(`[data-s~="${s}"]`);
        if (!el) continue;
        const offset =
          el.getBoundingClientRect().top -
          pane.getBoundingClientRect().top -
          pane.clientHeight / 3;
        pane.scrollTo({ top: pane.scrollTop + offset, behavior: "smooth" });
      }
    };
    const onOver = (e: MouseEvent) => {
      const el = (e.target as Element).closest("[data-s]");
      setActive(el ? ids(el)[0] : pinned);
    };
    const onClick = (e: MouseEvent) => {
      const el = (e.target as Element).closest("[data-s]");
      if (!el) {
        pinned = null;
        setActive(null);
        return;
      }
      const s = ids(el)[0];
      pinned = pinned === s ? null : s;
      setActive(pinned ?? s);
      if (
        pinned &&
        (el.classList.contains("chip") || el.classList.contains("gap"))
      )
        reveal(s);
    };
    const onLeave = () => setActive(pinned);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        pinned = null;
        setActive(null);
      }
    };

    root.addEventListener("mouseover", onOver);
    root.addEventListener("click", onClick);
    root.addEventListener("mouseleave", onLeave);
    document.addEventListener("keydown", onKey);
    jd.addEventListener("scroll", redraw, { passive: true });
    cv.addEventListener("scroll", redraw, { passive: true });
    window.addEventListener("resize", redraw);
    document.fonts.ready.then(draw);
    draw();
    return () => {
      root.removeEventListener("mouseover", onOver);
      root.removeEventListener("click", onClick);
      root.removeEventListener("mouseleave", onLeave);
      document.removeEventListener("keydown", onKey);
      jd.removeEventListener("scroll", redraw);
      cv.removeEventListener("scroll", redraw);
      window.removeEventListener("resize", redraw);
    };
  }, []);

  return (
    <div ref={rootRef} className="sm jobview">
      {children}
    </div>
  );
}
