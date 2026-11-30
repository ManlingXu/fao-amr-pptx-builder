import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {nativeChartPanels} from '../src/originals/chart-panels.mjs';

const files=JSON.parse(readFileSync(new URL('../dist/figures/catalog.json',import.meta.url)));
const page=files['cgiar-antimicrobial-use-in-smallholder-livestock-systems-in-3b653332'].pages[17];
const antibiotics='Treatment: Cattle: 84.536082474226802; Goat: 90.7\nDisease prevention: Cattle: 11.3';
const dewormer='Treatment: Cattle: 6.1728395061728394; Goat: 6.0\nDisease prevention: Cattle: 64.8';
test('two survey panels retain the exact publisher label on each series even when chart order changes',()=>{
  for (const charts of [[antibiotics,dewormer],[dewormer,antibiotics]]) {
    const {charts:bound,ambiguous}=nativeChartPanels(charts,page.panels);
    assert.equal(ambiguous,false);
    assert.ok(bound.some(t=>t.startsWith('Antibiotics | Treatment: Cattle: 84.53')));
    assert.ok(bound.some(t=>t.startsWith('Antihelminthic | Disease prevention: Cattle: 64.8')));
    assert.ok(bound.every(t=>!t.includes('Antihelminthic | Treatment: Cattle: 84.53')));
  }
});
test('unlabelled panels with shared series do not expose unmatched numbers as evidence',()=>{
  const missing=nativeChartPanels([antibiotics,dewormer]);
  assert.equal(missing.ambiguous,true);
  assert.deepEqual(missing.charts,[]);
  const stale=nativeChartPanels([antibiotics.replace('84.536082474226802','77'),dewormer],page.panels);
  assert.ok(stale.ambiguous);
  assert.ok(stale.charts.every(t=>!t.includes('77')));
});
test('explicit chart titles, distinct series and a single chart remain usable',()=>{
  const titled=nativeChartPanels(['Survey A\n'+antibiotics,'Survey B\n'+dewormer]);
  assert.ok(titled.charts.some(t=>t.startsWith('Survey A | Treatment: Cattle: 84.53')));
  assert.ok(titled.charts.some(t=>t.startsWith('Survey B | Treatment: Cattle: 6.17')));
  assert.equal(titled.ambiguous,false);
  assert.deepEqual(nativeChartPanels(['North: Yes: 40','South: Yes: 50']).charts,['North: Yes: 40','South: Yes: 50']);
  assert.deepEqual(nativeChartPanels([antibiotics]).charts,[antibiotics]);
});
