"use strict";
/* Kiln Protocol demo — miniature mirror of the core rules.
   Simulation with invented constants, not measured kiln data.
   Bench numbers are authoritative; this page is illustrative. */

var AMBIENT_C = 25;
var CONE6_C = 1222;          // cone 6 peak, stated model
var C_PER_CONE = 25;         // roughly +25 C per cone in this range
var HOLD_CONE_PER_HOUR = 0.5;
var CONTINUOUS_OVERHEAD = 1.8;
var TUNNEL_PIECES_PER_HOUR = 1.5;
var PIECES_PER_LOAD = 24;

/* Segments: [rate C/hour (negative = cooling), target C, hold minutes] */
var CURVES = {
  careful: {
    name: "Careful",
    segments: [[50,150,20],[80,450,0],[50,650,0],[120,1100,0],[60,1222,20],[-60,650,0],[-40,450,0],[-100,25,0]]
  },
  standard: {
    name: "Standard",
    segments: [[120,200,0],[150,550,0],[150,700,0],[180,1222,10],[-150,500,0],[-200,25,0]]
  },
  rush: {
    name: "Rush",
    segments: [[300,1222,0],[-350,25,0]]
  }
};

function mulberry32(seed) {
  var a = seed >>> 0;
  return function () {
    a |= 0; a = (a + 0x6D2B79F5) | 0;
    var t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
function clamp(x, lo, hi) { return Math.min(hi, Math.max(lo, x)); }
function range(rng, lo, hi) { return lo + rng() * (hi - lo); }

function curvePoints(curve) {
  /* Returns [{t: hours, c: temp}] starting at ambient. */
  var pts = [{ t: 0, c: AMBIENT_C }];
  var t = 0, prev = AMBIENT_C;
  curve.segments.forEach(function (s) {
    var rate = s[0], target = s[1], hold = s[2] || 0;
    t += Math.abs(target - prev) / Math.abs(rate);
    pts.push({ t: t, c: target });
    if (hold > 0) { t += hold / 60; pts.push({ t: t, c: target }); }
    prev = target;
  });
  return pts;
}
function peakC(curve) {
  return Math.max.apply(null, curve.segments.map(function (s) { return s[1]; }));
}
function holdAtPeakMin(curve) {
  var peak = peakC(curve), total = 0;
  curve.segments.forEach(function (s) { if (s[1] === peak) total += s[2] || 0; });
  return total;
}
function durationHours(curve) {
  var pts = curvePoints(curve);
  return pts[pts.length - 1].t;
}
function heatWorkCone(curve) {
  return 6 + (peakC(curve) - CONE6_C) / C_PER_CONE +
    (holdAtPeakMin(curve) / 60) * HOLD_CONE_PER_HOUR;
}
function maxRampBetween(curve, lo, hi) {
  var prev = AMBIENT_C, best = 0;
  curve.segments.forEach(function (s) {
    var target = s[1];
    var segLo = Math.min(prev, target), segHi = Math.max(prev, target);
    if (segHi > lo && segLo < hi) best = Math.max(best, Math.abs(s[0]));
    prev = target;
  });
  return best;
}

function maxHeatingRampBetween(curve, lo, hi) {
  var prev = AMBIENT_C, best = 0;
  curve.segments.forEach(function (s) {
    var target = s[1];
    if (s[0] > 0 && target > lo && prev < hi) best = Math.max(best, s[0]);
    prev = target;
  });
  return best;
}

function generatePieces(mix, seed) {
  var rng = mulberry32(seed);
  var clays = ["earthenware", "stoneware", "porcelain"];
  var pieces = [];
  for (var i = 0; i < PIECES_PER_LOAD; i++) {
    var p = { id: "P" + (i + 1), clay: "stoneware", targetCone: 6,
              thicknessMm: range(rng, 6, 9), moisture: range(rng, 0.02, 0.05) };
    if (mix === "mixed") {
      p.clay = clays[Math.floor(rng() * 3)];
      p.targetCone = 5 + Math.floor(rng() * 3); /* cones 5-7 */
      p.thicknessMm = range(rng, 5, 16);
      p.moisture = range(rng, 0.02, 0.18);
    } else if (mix === "wet") {
      p.thicknessMm = range(rng, 7, 12);
      p.moisture = range(rng, 0.15, 0.28);
    } else if (mix === "thick") {
      p.targetCone = range(rng, 5.5, 6.5);
      p.thicknessMm = range(rng, 16, 26);
      p.moisture = range(rng, 0.04, 0.10);
    }
    pieces.push(p);
  }
  return pieces;
}

function evaluatePiece(piece, curve, rng) {
  var cone = heatWorkCone(curve);
  var diff = cone - piece.targetCone;
  var maturity = Math.abs(diff) <= 0.5 ? "mature" : (diff < 0 ? "under" : "over");

  var steamRamp = maxHeatingRampBetween(curve, AMBIENT_C, 200);
  var steamRisk = clamp(
    Math.max(0, (piece.moisture - 0.08) / 0.20) *
    Math.max(0, (steamRamp - 100) / 200), 0, 0.95);
  var quartzRamp = maxRampBetween(curve, 500, 650);
  var quartzRisk = clamp(
    Math.max(0, (quartzRamp - 100) / 300) * (piece.thicknessMm / 25), 0, 0.95);
  var crackRisk = clamp(1 - (1 - steamRisk) * (1 - quartzRisk), 0, 0.95);
  var cracked = rng ? (rng() < crackRisk) : (crackRisk >= 0.5);

  var defects = [];
  if (steamRisk > 0.05) defects.push("steam-crack risk");
  if (quartzRisk > 0.05) defects.push("quartz-inversion risk");
  if (maturity === "under") defects.push("immature glaze");
  if (maturity === "over") defects.push("bloating/running risk");
  if (cracked) defects.push("cracked");

  var quality = 1 - Math.min(0.8, Math.abs(diff) * 0.40) - crackRisk * 0.25;
  if (cracked) quality = Math.min(quality, 0.10);
  quality = clamp(quality, 0, 1);
  return { piece: piece, maturity: maturity, quality: quality,
           cracked: cracked, crackRisk: crackRisk, defects: defects };
}

function summarise(outcomes, durationH, peak) {
  var good = outcomes.filter(function (o) { return o.quality >= 0.7 && !o.cracked; }).length;
  var cracked = outcomes.filter(function (o) { return o.cracked; }).length;
  var meanQ = outcomes.reduce(function (a, o) { return a + o.quality; }, 0) / outcomes.length;
  var energy = 1 * durationH * Math.pow(peak / 1000, 2); /* one load */
  return {
    pieces: outcomes.length, good: good, cracked: cracked, meanQuality: meanQ,
    durationHours: durationH,
    throughputGoodPerDay: good * 24 / durationH,
    energyProxy: energy,
    costPerGood: energy / Math.max(good, 1)
  };
}

function simulateBatch(mix, curveKey, seed) {
  var curve = CURVES[curveKey];
  var pieces = generatePieces(mix, seed);
  var rng = mulberry32(seed * 7919 + 13);
  var outcomes = pieces.map(function (p) { return evaluatePiece(p, curve, rng); });
  return { curve: curve, outcomes: outcomes,
           summary: summarise(outcomes, durationHours(curve), peakC(curve)) };
}

function simulateContinuous(mix, seed) {
  /* Each piece on its own ideal curve (target cone, safe ramps):
     quality high, cracking rare but nonzero for wet thick pieces,
     energy multiplied by the per-piece overhead, throughput capped
     by the stated tunnel rate. */
  var pieces = generatePieces(mix, seed);
  var rng = mulberry32(seed * 104729 + 7);
  var outcomes = pieces.map(function (p) {
    var residual = clamp((p.moisture - 0.10) * (p.thicknessMm / 20), 0, 0.2);
    var cracked = rng() < residual * 0.25;
    var quality = cracked ? 0.08 : clamp(0.96 - residual * 0.2, 0, 1);
    return { piece: p, maturity: "mature", quality: quality,
             cracked: cracked, crackRisk: residual * 0.25, defects: cracked ? ["cracked"] : [] };
  });
  var ideal = CURVES.careful;
  var s = summarise(outcomes, durationHours(ideal), peakC(ideal));
  s.energyProxy *= CONTINUOUS_OVERHEAD;
  s.costPerGood = s.energyProxy / Math.max(s.good, 1);
  s.throughputGoodPerDay = Math.min(
    s.good * TUNNEL_PIECES_PER_HOUR * 24 / s.pieces,
    TUNNEL_PIECES_PER_HOUR * 24);
  return s;
}

/* ---------- rendering ---------- */

var seed = 42;
var reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
var animationId = null;

function drawChart(curve, progress) {
  var canvas = document.getElementById("chart");
  var ctx = canvas.getContext("2d");
  var W = canvas.width, H = canvas.height;
  var padL = 64, padR = 20, padT = 24, padB = 48;
  var pts = curvePoints(curve);
  var maxT = pts[pts.length - 1].t;
  var maxC = 1300;
  function x(t) { return padL + (W - padL - padR) * (t / maxT); }
  function y(c) { return H - padB - (H - padT - padB) * (c / maxC); }

  ctx.clearRect(0, 0, W, H);
  /* danger bands */
  ctx.fillStyle = "rgba(127,179,217,0.16)";
  ctx.fillRect(padL, y(200), W - padL - padR, y(0) - y(200));
  ctx.fillStyle = "rgba(232,161,58,0.18)";
  ctx.fillRect(padL, y(650), W - padL - padR, y(500) - y(650));
  ctx.fillStyle = "#c9ae92";
  ctx.font = "14px system-ui, sans-serif";
  ctx.fillText("steam band <200 °C", padL + 8, y(120));
  ctx.fillText("quartz band 500–650 °C", padL + 8, y(575));
  /* axes */
  ctx.strokeStyle = "#553b26";
  ctx.beginPath();
  ctx.moveTo(padL, padT); ctx.lineTo(padL, H - padB); ctx.lineTo(W - padR, H - padB);
  ctx.stroke();
  ctx.fillStyle = "#c9ae92";
  [0, 250, 500, 750, 1000, 1250].forEach(function (c) {
    ctx.fillText(c + " °C", 4, y(c) + 4);
    ctx.strokeStyle = "rgba(85,59,38,0.4)";
    ctx.beginPath(); ctx.moveTo(padL, y(c)); ctx.lineTo(W - padR, y(c)); ctx.stroke();
  });
  ctx.fillText("time (hours) →  total " + maxT.toFixed(1) + " h", padL, H - 14);
  /* curve, optionally only up to progress fraction of duration */
  var cutoff = maxT * progress;
  ctx.strokeStyle = "#f4c95d";
  ctx.lineWidth = 3;
  ctx.beginPath();
  var started = false, last = null;
  for (var i = 0; i < pts.length; i++) {
    var p = pts[i];
    if (p.t <= cutoff) {
      if (!started) { ctx.moveTo(x(p.t), y(p.c)); started = true; }
      else ctx.lineTo(x(p.t), y(p.c));
      last = p;
    } else if (last) {
      var f = (cutoff - last.t) / (p.t - last.t || 1);
      ctx.lineTo(x(cutoff), y(last.c + f * (p.c - last.c)));
      break;
    }
  }
  ctx.stroke();
  ctx.lineWidth = 1;
  /* peak marker + label */
  var peak = peakC(curve);
  var peakPt = pts.filter(function (p) { return p.c === peak; })[0];
  if (peakPt && peakPt.t <= cutoff) {
    ctx.fillStyle = "#f4c95d";
    ctx.beginPath(); ctx.arc(x(peakPt.t), y(peak), 5, 0, Math.PI * 2); ctx.fill();
    ctx.fillText("peak " + peak + " °C · cone " + heatWorkCone(curve).toFixed(2),
                 Math.min(x(peakPt.t) + 10, W - 240), y(peak) - 10);
  }
}

var VESSEL = { earthenware: "🏺", stoneware: "🍶", porcelain: "🍵" };

function outcomeWord(o) {
  if (o.cracked) return { cls: "cracked", symbol: "✕", word: "Cracked" };
  if (o.maturity === "under") return { cls: "under", symbol: "◐", word: "Under-fired" };
  if (o.maturity === "over") return { cls: "over", symbol: "▲", word: "Over-fired" };
  return { cls: "good", symbol: "✓", word: "Good — mature" };
}

function render() {
  var curveKey = document.getElementById("curve").value;
  var mix = document.getElementById("load").value;
  var batch = simulateBatch(mix, curveKey, seed);
  var cont = simulateContinuous(mix, seed);
  var s = batch.summary;

  document.getElementById("c-good").textContent = s.good + " / " + s.pieces;
  document.getElementById("c-cracked").textContent = String(s.cracked);
  document.getElementById("c-quality").textContent = s.meanQuality.toFixed(2);
  document.getElementById("c-throughput").textContent = s.throughputGoodPerDay.toFixed(1);
  document.getElementById("c-cost").textContent = s.costPerGood.toFixed(2);

  document.getElementById("curve-summary").textContent =
    batch.curve.name + " curve: peak " + peakC(batch.curve) + " °C, heat work cone " +
    heatWorkCone(batch.curve).toFixed(2) + ", duration " + s.durationHours.toFixed(1) +
    " hours per load, fastest ramp through the quartz band " +
    maxRampBetween(batch.curve, 500, 650) + " °C/hour, fastest heating ramp below 200 °C " +
    maxHeatingRampBetween(batch.curve, AMBIENT_C, 200) + " °C/hour. Seed " + seed + ".";
  document.getElementById("chart").setAttribute("aria-label",
    "Firing curve chart. " + document.getElementById("curve-summary").textContent);

  document.getElementById("comparison").textContent =
    "Batch vs continuous (same load, simulation): batch gives " + s.good + " good, " +
    s.cracked + " cracked, mean quality " + s.meanQuality.toFixed(2) +
    ", cost per good " + s.costPerGood.toFixed(2) + ", throughput " +
    s.throughputGoodPerDay.toFixed(1) + " good/day. Continuous (each piece on its own " +
    "ideal curve, " + CONTINUOUS_OVERHEAD + "× energy overhead, tunnel cap " +
    TUNNEL_PIECES_PER_HOUR + " pieces/hour) gives " + cont.good + " good, " +
    cont.cracked + " cracked, mean quality " + cont.meanQuality.toFixed(2) +
    ", cost per good " + cont.costPerGood.toFixed(2) + ", throughput " +
    cont.throughputGoodPerDay.toFixed(1) + " good/day. " +
    (cont.costPerGood > s.costPerGood
      ? "Continuous wins on quality but loses on cost per good piece here."
      : "Continuous is not dearer per good piece here — the batch losses outweigh its overhead.");

  var shelves = document.getElementById("shelves");
  shelves.innerHTML = "";
  for (var shelf = 0; shelf < 4; shelf++) {
    var section = document.createElement("section");
    section.className = "shelf";
    var h = document.createElement("h3");
    h.textContent = "Shelf " + (shelf + 1) + " of 4";
    section.appendChild(h);
    var grid = document.createElement("div");
    grid.className = "pieces";
    batch.outcomes.slice(shelf * 6, shelf * 6 + 6).forEach(function (o) {
      var w = outcomeWord(o);
      var tile = document.createElement("div");
      tile.className = "piece " + w.cls;
      tile.tabIndex = 0;
      tile.setAttribute("aria-label",
        o.piece.id + ", " + o.piece.clay + ", target cone " + o.piece.targetCone +
        ": " + w.word + ", quality " + o.quality.toFixed(2) +
        (o.defects.length ? ", defects: " + o.defects.join(", ") : ", no defects"));
      tile.innerHTML =
        '<div class="vessel" aria-hidden="true">' + (VESSEL[o.piece.clay] || "🏺") + "</div>" +
        '<div class="word">' + w.symbol + " " + w.word + "</div>" +
        '<div class="detail">' + o.piece.id + " · " + o.piece.clay +
        " · cone " + o.piece.targetCone + "<br>quality " + o.quality.toFixed(2) +
        " · crack risk " + Math.round(o.crackRisk * 100) + "%<br>" +
        o.piece.thicknessMm.toFixed(0) + " mm · moisture " +
        Math.round(o.piece.moisture * 100) + "%" +
        (o.defects.length ? "<br>" + o.defects.join(", ") : "") + "</div>";
      grid.appendChild(tile);
    });
    section.appendChild(grid);
    shelves.appendChild(section);
  }

  if (animationId) cancelAnimationFrame(animationId);
  if (reducedMotion) {
    drawChart(batch.curve, 1);
  } else {
    var start = null;
    var step = function (ts) {
      if (!start) start = ts;
      var progress = Math.min(1, (ts - start) / 1400);
      drawChart(batch.curve, progress);
      if (progress < 1) animationId = requestAnimationFrame(step);
    };
    animationId = requestAnimationFrame(step);
  }
}

document.getElementById("curve").addEventListener("change", render);
document.getElementById("load").addEventListener("change", render);
document.getElementById("refire").addEventListener("click", function () {
  seed += 1;
  render();
});

document.getElementById("loading").hidden = true;
document.getElementById("app").hidden = false;
render();
