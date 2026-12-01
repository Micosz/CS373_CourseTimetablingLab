"""Results at equal search budgets of 10,000 and 50,000 evaluations per run (issues #33, #52).

    python3 experiments/convergence/analyze_convergence.py

Standard library only. Reads ``b50000/experiment.json.gz``: Greedy, HC, SA and GA in both room modes
(weekly and fixed) on the 30 test seeds 1001-1030, each run to 50,000 evaluations. The budget is the
number of timetable evaluations per run, not a number of independent runs.

None of the methods uses its budget to plan the search (SA's calibration only differs below 9
evaluations), so the best-so-far point of the trace at evaluation E is the result the same seed
gives with budget E. The script checks this against the stored, independently validated budget-500
runs (``experiments/final``) and checks that the trace end equals the validated metrics at 50,000.

Outputs (all generated; do not edit by hand):

- ``convergence.csv``: best-so-far per run at each budget level, last improvement, convergence points
- ``summary.csv`` / ``summary.json``: means per mode, method and budget; tests at 10,000 and 50,000
- ``report.md``: the tables used by the README and the report
- ``convergence.svg``: weekly mode, unassigned meetings and Lab-room hours used by meetings that do
  not need a Lab, against the budget (log scale)

Metric: Lab-room hours used by meetings that do not need a Lab = the length of every scheduled
weekly meeting placed in a Lab room in a week in which that meeting does not need a Lab. It is not
the idle time of Lab rooms, and unassigned meetings add nothing to it, so it is always reported next
to the number of unassigned meetings.

Convergence criterion (fixed before looking at the curves, issue #33): a run has converged at
evaluation E when its best-so-far does not improve during the next WINDOW evaluations.
"""
import csv
import gzip
import json
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / 'engine'))
import analyze  # noqa: E402

LEVELS = [50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000, 50000]
KEY_BUDGETS = [10000, 50000]
WINDOWS = [5000, 10000]
MODES = ['weekly', 'fixed']
METHODS = ['greedy', 'hc', 'sa', 'ga']
SEARCH = ['hc', 'sa', 'ga']
SEEDS = list(range(1001, 1031))
LABEL = {'greedy': 'Greedy', 'hc': 'HC', 'sa': 'SA', 'ga': 'GA'}
MODE_TH = {'weekly': 'เลือกห้องรายสัปดาห์ (weekly)', 'fixed': 'ล็อกห้องทั้งเทอม (fixed)'}
TERM = 'ชั่วโมงที่ใช้ห้อง Lab กับคาบที่ไม่ต้องใช้ Lab'
SHORT = 'ใช้ห้อง Lab กับคาบที่ไม่ต้องใช้ Lab (ชม.)'


def load_runs(path):
    return json.loads(gzip.decompress(Path(path).read_bytes()))['batch']['results']


def best_at(trace, budget):
    best = None
    for point in trace:
        if point['evaluations'] > budget:
            break
        best = point['objectives']
    return best


def improvements(trace):
    """Evaluations at which best-so-far strictly improved (the first point counts as the start)."""
    out, best = [], None
    for point in trace:
        if best is None or point['objectives'] < best:
            out.append(point['evaluations'])
            best = point['objectives']
    return out


def converged_at(trace, budget, window):
    steps = improvements(trace) + [budget + 1]
    for here, nxt in zip(steps, steps[1:]):
        if nxt - here > window and here + window <= budget:
            return here
    return None


def at_budget(run, budget):
    """The run as it would have ended with this budget (best-so-far of its trace)."""
    u, minutes, changes = best_at(run['trace'], budget)
    out = dict(run)
    out['metrics'] = dict(run['metrics'], unassigned_weekly_sessions=u, unnecessary_lab_minutes=minutes,
                          unnecessary_lab_hours=minutes / 60, room_changes=changes)
    out['budget'] = budget
    return out


def check_trace(runs):
    """Trace end == validated metrics, and trace at 500 == the stored validated budget-500 runs."""
    for r in runs:
        if tuple(best_at(r['trace'], r['budget'])) != analyze.objectives(r):
            raise SystemExit(f"trace end differs from validated metrics: {r['room_mode']} {r['algorithm']} {r['seed']}")
    stored = {(r['room_mode'], r['algorithm'], r['seed']): r
              for r in load_runs(ROOT / 'experiments/final/experiment.json.gz') if r['budget'] == 500 or r['algorithm'] == 'greedy'}
    checked = 0
    for r in runs:
        other = stored.get((r['room_mode'], r['algorithm'], r['seed']))
        if other is None:
            continue
        if tuple(best_at(r['trace'], 500)) != analyze.objectives(other):
            raise SystemExit(f"prefix mismatch {r['room_mode']} {r['algorithm']} {r['seed']} @ 500")
        checked += 1
    return checked


def mean_sd(values):
    return statistics.fmean(values), (statistics.stdev(values) if len(values) > 1 else 0.0)


def describe(runs):
    u = [r['metrics']['unassigned_weekly_sessions'] for r in runs]
    h = [r['metrics']['unnecessary_lab_minutes'] / 60 for r in runs]
    c = [r['metrics']['room_changes'] for r in runs]
    return {'runs': len(runs), 'all_assigned_runs': sum(v == 0 for v in u),
            'mean_unassigned': statistics.fmean(u), 'max_unassigned': max(u),
            'mean_lab_hours': mean_sd(h)[0], 'sd_lab_hours': mean_sd(h)[1],
            'zero_lab_hour_runs': sum(v == 0 for v in h),
            'mean_room_changes': mean_sd(c)[0], 'sd_room_changes': mean_sd(c)[1]}


def change_10k_to_50k(by_budget, mode, method):
    """Paired by seed: did the same run improve between 10,000 and 50,000 evaluations?"""
    a = {r['seed']: r for r in by_budget[10000] if r['room_mode'] == mode and r['algorithm'] == method}
    b = {r['seed']: r for r in by_budget[50000] if r['room_mode'] == mode and r['algorithm'] == method}
    seeds = sorted(set(a) & set(b))
    better = sum(analyze.objectives(b[s]) < analyze.objectives(a[s]) for s in seeds)
    d = lambda key: statistics.fmean(b[s]['metrics'][key] - a[s]['metrics'][key] for s in seeds)
    return {'room_mode': mode, 'algorithm': method, 'n': len(seeds), 'improved_runs': better,
            'mean_change_unassigned': d('unassigned_weekly_sessions'),
            'mean_change_lab_hours': d('unnecessary_lab_hours'), 'mean_change_room_changes': d('room_changes')}


def lower_bound_rows(by_budget, bound):
    rows = []
    for budget in KEY_BUDGETS:
        for m in SEARCH:
            runs = [r for r in by_budget[budget] if r['room_mode'] == 'weekly' and r['algorithm'] == m]
            zero = [r for r in runs if r['metrics']['unassigned_weekly_sessions'] == 0 and r['metrics']['unnecessary_lab_minutes'] == 0]
            gaps = sorted(r['metrics']['room_changes'] - bound for r in zero)
            rows.append({'budget': budget, 'algorithm': m, 'runs': len(runs), 'zero_zero_runs': len(zero),
                         'at_bound_runs': sum(g == 0 for g in gaps), 'max_gap': max(gaps) if gaps else None})
    return rows


# --- SVG (weekly mode, HC / SA / GA, 30 seeds) ------------------------------
COLOR = {'hc': '#2a78d6', 'sa': '#eb6834', 'ga': '#1baf7a'}
DASH = {'hc': '', 'sa': ' stroke-dasharray="10 6"', 'ga': ' stroke-dasharray="3 5"'}


def marker(m, x, y):
    c = COLOR[m]
    if m == 'hc':
        return f'<circle cx="{x:.1f}" cy="{y:.1f}" r="5" fill="{c}" stroke="#fff" stroke-width="2"/>'
    if m == 'sa':
        return f'<rect x="{x - 5:.1f}" y="{y - 5:.1f}" width="10" height="10" fill="{c}" stroke="#fff" stroke-width="2"/>'
    return f'<path d="M{x:.1f} {y - 6:.1f}L{x + 6:.1f} {y + 5:.1f}L{x - 6:.1f} {y + 5:.1f}Z" fill="{c}" stroke="#fff" stroke-width="2"/>'


def svg(table):
    w, h, left, right = 1100, 640, 90, 960
    panels = [('mean_unassigned', 'คาบที่ยังจัดไม่ได้ (เฉลี่ย ต่อรัน)', 40, 190),
              ('mean_lab_hours', TERM + ' (เฉลี่ย)', 270, 560)]
    lo, hi = math.log10(LEVELS[0]), math.log10(LEVELS[-1])
    sx = lambda b: left + (math.log10(b) - lo) / (hi - lo) * (right - left)
    p = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" role="img" font-family="{analyze.FONT}" '
         f'aria-label="โหมดเลือกห้องรายสัปดาห์ 30 seed: คาบที่ยังจัดไม่ได้เฉลี่ย และ{TERM}เฉลี่ย ของ HC SA GA ตามงบ 50 ถึง 50,000 ครั้งประเมินตารางต่อรัน แกนนอนแบบ log">',
         f'<rect width="{w}" height="{h}" fill="#ffffff"/>']
    for key, title, top, bottom in panels:
        vmax = max(table[('weekly', m, b)][key] for m in SEARCH for b in LEVELS)
        step = 1 if vmax <= 4 else 50
        ymax = max(step, math.ceil(vmax / step) * step)
        sy = lambda v, top=top, bottom=bottom, ymax=ymax: bottom - v / ymax * (bottom - top)
        p.append(f'<text x="{left}" y="{top - 14}" font-size="20" font-weight="700" fill="#222">{analyze.esc(title)}</text>')
        v = 0
        while v <= ymax + 1e-9:
            p.append(f'<line x1="{left}" y1="{sy(v):.1f}" x2="{right}" y2="{sy(v):.1f}" stroke="{"#8a8a8a" if v == 0 else "#e6e6e6"}" stroke-width="1.5"/>'
                     f'<text x="{left - 12}" y="{sy(v) + 7:.1f}" text-anchor="end" font-size="18" fill="#555">{v:g}</text>')
            v += step
        for m in SEARCH:
            pts = [(sx(b), sy(table[('weekly', m, b)][key])) for b in LEVELS]
            p.append(f'<polyline points="{" ".join(f"{x:.1f},{y:.1f}" for x, y in pts)}" fill="none" stroke="{COLOR[m]}" stroke-width="3"{DASH[m]}/>')
            p.extend(marker(m, x, y) for x, y in pts)
        ends = sorted(((sy(table[('weekly', m, LEVELS[-1])][key]), m) for m in SEARCH))
        last = -1e9
        for y, m in ends:
            y = max(y, last + 22)
            last = y
            val = table[('weekly', m, LEVELS[-1])][key]
            p.append(f'<text x="{right + 14}" y="{y + 6:.1f}" font-size="18" fill="#222"><tspan font-weight="700">{LABEL[m]}</tspan> {val:.1f}</text>')
    for b in LEVELS:
        x = sx(b)
        p.append(f'<line x1="{x:.1f}" y1="560" x2="{x:.1f}" y2="566" stroke="#8a8a8a" stroke-width="1.5"/>'
                 f'<text x="{x:.1f}" y="588" text-anchor="middle" font-size="17" fill="#555">{b:,}</text>')
    p.append(f'<text x="{(left + right) / 2:.0f}" y="624" text-anchor="middle" font-size="18" fill="#555">งบ: จำนวนครั้งประเมินตารางต่อรัน (แกน log)</text>')
    lx = right - 300
    for i, m in enumerate(SEARCH):
        x = lx + i * 100
        p.append(f'<line x1="{x - 16}" y1="{20}" x2="{x + 16}" y2="{20}" stroke="{COLOR[m]}" stroke-width="3"{DASH[m]}/>' + marker(m, x, 20)
                 + f'<text x="{x + 24}" y="{26}" font-size="18" fill="#222">{LABEL[m]}</text>')
    p.append('</svg>')
    return '\n'.join(p)


# --- report.md -----------------------------------------------------------------
def f1(v):
    return f'{v:,.1f}'


def p_text(p):
    return '< 0.001' if p < 0.001 else f'{p:.3f}'


def report(table, tests, changes, modes, bound, bounds, convergence, checked):
    out = ['# ผลที่งบค้นหาเท่ากัน: 10,000 และ 50,000 ครั้งประเมินตารางต่อรัน', '',
           '> สร้างโดย `analyze_convergence.py` ห้ามแก้มือ', '',
           f'ชุดข้อมูลหลัก (Fall CS Weekly Labs v2), seed ทดสอบ 1001–1030 ทั้งสองโหมดห้อง, พารามิเตอร์ที่จูนที่งบ 500 '
           f'ทุกรันรันถึง 50,000 ครั้งประเมินตาราง ค่าที่ 10,000 คือ best-so-far ของรันเดียวกัน ณ ครั้งประเมินที่ 10,000 '
           f'ตรวจ trace กับรันงบ 500 ที่ผ่านตัวตรวจอิสระแล้ว {checked} รัน ตรงกันทุกรัน และค่าที่ปลาย trace ตรงกับค่าที่ตัวตรวจอิสระนับทุกรัน', '',
           f'**{TERM}** นับตามความยาวของคาบที่จัดลงห้อง Lab ในสัปดาห์ที่คาบนั้นไม่ต้องใช้ Lab '
           '(เช่น คาบ 2 ชั่วโมงที่ใช้ Lab เป็นห้องสำรองเพราะห้องธรรมดาที่เหมาะสมเต็ม นับ 2 ชั่วโมง) '
           'ไม่ใช่ชั่วโมงที่ห้อง Lab ว่าง และไม่นับคาบที่จัดไม่ได้ จึงต้องอ่านคู่กับจำนวนคาบที่ยังจัดไม่ได้เสมอ', '']
    for budget in KEY_BUDGETS:
        out += [f'## งบ {budget:,} ครั้งประเมินตารางต่อรัน', '']
        for mode in MODES:
            out += [f'### {MODE_TH[mode]}', '',
                    f'| วิธี | รันที่จัดครบ (จาก 30) | คาบที่ยังจัดไม่ได้ เฉลี่ย (สูงสุด) | {SHORT} เฉลี่ย ± SD | รันที่ได้ 0 ชม. | เปลี่ยนห้อง (ครั้ง) เฉลี่ย ± SD |',
                    '|---|---:|---:|---:|---:|---:|']
            for m in METHODS:
                s = table[(mode, m, budget)]
                out.append(f"| {LABEL[m]} | {s['all_assigned_runs']} | {s['mean_unassigned']:.2f} ({s['max_unassigned']}) | "
                           f"{f1(s['mean_lab_hours'])} ± {f1(s['sd_lab_hours'])} | {s['zero_lab_hour_runs']} | "
                           f"{f1(s['mean_room_changes'])} ± {f1(s['sd_room_changes'])} |")
            t = tests[(mode, budget)]
            fr = t['friedman']
            ranks = ', '.join(f"{LABEL[m]} {r:.2f}" for m, r in zip(fr['methods'], fr['mean_ranks']))
            out += ['', f"Friedman (n = {fr['n']}, จัดอันดับแบบ lexicographic): χ² = {fr['statistic']:.2f}, df = {fr['df']}, "
                        f"p {p_text(fr['p_value']) if fr['p_value'] < 0.001 else '= ' + p_text(fr['p_value'])} อันดับเฉลี่ย (น้อย = ดี): {ranks}", '',
                    '| คู่ (A vs B) | A ดีกว่า / เสมอ / B ดีกว่า | p (Holm) | สรุป |', '|---|---:|---:|---|']
            for pr in t['pairwise']:
                verdict = (f"{LABEL[pr['a']] if pr['a_better'] > pr['b_better'] else LABEL[pr['b']]} ดีกว่าอย่างมีนัยสำคัญ"
                           if pr['significant'] else 'แยกกันไม่ได้')
                out.append(f"| {LABEL[pr['a']]} vs {LABEL[pr['b']]} | {pr['a_better']} / {pr['ties']} / {pr['b_better']} | {p_text(pr['p_holm'])} | {verdict} |")
            out.append('')
    out += ['## จาก 10,000 ไป 50,000: วิธีไหนยังดีขึ้น', '',
            'จับคู่รันเดียวกัน (seed เดียวกัน) ระหว่างจุดที่ 10,000 กับปลายรันที่ 50,000', '',
            f'| โหมด | วิธี | รันที่ดีขึ้น (จาก 30) | Δ คาบที่ยังจัดไม่ได้ | Δ {SHORT} | Δ เปลี่ยนห้อง |', '|---|---|---:|---:|---:|---:|']
    for c in changes:
        if c['algorithm'] == 'greedy':
            continue
        out.append(f"| {c['room_mode']} | {LABEL[c['algorithm']]} | {c['improved_runs']} | {c['mean_change_unassigned']:+.2f} | "
                   f"{c['mean_change_lab_hours']:+.1f} | {c['mean_change_room_changes']:+.1f} |")
    out += ['', '## ล็อกห้องทั้งเทอม (fixed) เทียบ เลือกห้องรายสัปดาห์ (weekly) ที่งบเท่ากัน', '',
            'จับคู่ตาม seed · Δ = fixed − weekly · Wilcoxon แบบจับคู่ ปรับ Holm ภายในแต่ละ metric และงบ', '',
            '| งบ | metric | วิธี | fixed มากกว่า (จาก 30) | Δ เฉลี่ย | p (Holm) |', '|---:|---|---|---:|---:|---:|']
    names = {'unnecessary_lab_hours': SHORT, 'unassigned_weekly_sessions': 'คาบที่ยังจัดไม่ได้'}
    for budget in KEY_BUDGETS:
        for row in modes[budget]:
            out.append(f"| {budget:,} | {names[row['metric']]} | {LABEL[row['algorithm']]} | {row['fixed_higher']} | "
                       f"{row['mean_fixed_minus_weekly']:+,.1f} | {p_text(row['p_holm'])} |")
    out += ['', f'## เทียบกับค่าต่ำสุดของการเปลี่ยนห้อง (โหมด weekly, lower bound = {bound} ครั้ง)', '',
            'ตารางที่จัดครบและไม่มีชั่วโมงที่ใช้ห้อง Lab กับคาบที่ไม่ต้องใช้ Lab ต้องเปลี่ยนห้องอย่างน้อย '
            f'{bound} ครั้ง (คาบที่สลับระหว่างสัปดาห์ Lab กับสัปดาห์ที่ไม่ต้องใช้ Lab ต้องเปลี่ยนประเภทห้อง) '
            'รันที่ได้ 0 คาบ 0 ชม. และเปลี่ยนห้องเท่าค่านี้จึงดีที่สุดตามเกณฑ์สามข้อ ข้อนี้มาจาก lower bound ไม่ได้มาจากการที่รันครบงบ '
            'ส่วนรันอื่นบอกได้เพียงว่าห่างจากค่าต่ำสุดไม่เกินเท่าไร', '',
            '| งบ | วิธี | รันที่ได้ 0 คาบ และ 0 ชม. | ในนั้นเท่ากับ lower bound | ห่างจาก lower bound มากสุด (ครั้ง) |', '|---:|---|---:|---:|---:|']
    for row in bounds:
        out.append(f"| {row['budget']:,} | {LABEL[row['algorithm']]} | {row['zero_zero_runs']} / {row['runs']} | {row['at_bound_runs']} | "
                   f"{'–' if row['max_gap'] is None else row['max_gap']} |")
    out += ['', '## ค้นหาต่อแล้วยังดีขึ้นไหม (โหมด weekly)', '',
            '| วิธี | ดีขึ้นอีกหลังไม่ดีขึ้นติดกัน 5,000 ครั้ง | ดีขึ้นอีกหลังไม่ดีขึ้นติดกัน 10,000 ครั้ง | ครั้งสุดท้ายที่ดีขึ้น (มัธยฐาน) | ยังดีขึ้นหลังครั้งที่ 30,000 |',
            '|---|---:|---:|---:|---:|']
    for m in SEARCH:
        c = convergence[m]
        out.append(f"| {LABEL[m]} | {c['resumed_after_5000']}/30 | {c['resumed_after_10000']}/30 | {c['median_last']:,.0f} | {c['after_30000']}/30 |")
    out.append('')
    return '\n'.join(out)


def main():
    runs = [r for r in load_runs(HERE / 'b50000' / 'experiment.json.gz') if analyze.ok(r)]
    keys = {(r['room_mode'], r['algorithm'], r['seed']) for r in runs}
    missing = [(mo, m, s) for mo in MODES for m in METHODS for s in SEEDS if (mo, m, s) not in keys]
    if missing:
        raise SystemExit(f'{len(missing)} runs missing, e.g. {missing[:3]}')
    runs = [r for r in runs if r['seed'] in SEEDS]
    checked = check_trace(runs)
    by_budget = {b: [at_budget(r, b) for r in runs] for b in LEVELS}

    table = {}
    for b in LEVELS:
        for mode in MODES:
            for m in METHODS:
                table[(mode, m, b)] = describe([r for r in by_budget[b] if r['room_mode'] == mode and r['algorithm'] == m])
    tests = {(mode, b): analyze.method_tests(by_budget[b], mode) for mode in MODES for b in KEY_BUDGETS}
    changes = [change_10k_to_50k(by_budget, mode, m) for mode in MODES for m in METHODS]
    modes = {b: analyze.mode_tests(by_budget[b]) for b in KEY_BUDGETS}
    dataset = json.loads(gzip.decompress((ROOT / 'data/fall-cs.json.gz').read_bytes()))
    bound = analyze.room_change_bound(dataset)[0]
    bounds = lower_bound_rows(by_budget, bound)

    rows = []
    for r in sorted(runs, key=lambda r: (MODES.index(r['room_mode']), METHODS.index(r['algorithm']), r['seed'])):
        row = {'room_mode': r['room_mode'], 'algorithm': r['algorithm'], 'seed': r['seed']}
        for b in LEVELS:
            u, minutes, changes_ = best_at(r['trace'], b)
            row[f'unassigned_{b}'], row[f'lab_hours_{b}'], row[f'room_changes_{b}'] = u, minutes / 60, changes_
        row['last_improvement'] = improvements(r['trace'])[-1]
        for wdw in WINDOWS:
            row[f'converged_at_w{wdw}'] = converged_at(r['trace'], r['budget'], wdw)
        rows.append(row)
    with open(HERE / 'convergence.csv', 'w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    convergence = {}
    for m in SEARCH:
        mine = [r for r in runs if r['room_mode'] == 'weekly' and r['algorithm'] == m]
        steps = [improvements(r['trace']) for r in mine]
        resumed = lambda wdw: sum(any(b - a > wdw for a, b in zip(s, s[1:])) for s in steps)
        convergence[m] = {'resumed_after_5000': resumed(5000), 'resumed_after_10000': resumed(10000),
                          'median_last': statistics.median(s[-1] for s in steps),
                          'after_30000': sum(s[-1] > 30000 for s in steps)}

    with open(HERE / 'summary.csv', 'w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(['room_mode', 'algorithm', 'budget', 'runs', 'all_assigned_runs', 'mean_unassigned',
                         'mean_lab_hours', 'sd_lab_hours', 'zero_lab_hour_runs', 'mean_room_changes'])
        for mode in MODES:
            for m in METHODS:
                for b in LEVELS:
                    s = table[(mode, m, b)]
                    writer.writerow([mode, m, b, s['runs'], s['all_assigned_runs'], round(s['mean_unassigned'], 2),
                                     round(s['mean_lab_hours'], 2), round(s['sd_lab_hours'], 2), s['zero_lab_hour_runs'],
                                     round(s['mean_room_changes'], 1)])
    summary = {
        'levels': LEVELS, 'key_budgets': KEY_BUDGETS, 'seeds': SEEDS, 'trace_checks_against_budget_500': checked,
        'metric': f'{TERM}: length of each scheduled meeting placed in a Lab room in a week where it does not need a Lab; '
                  'unassigned meetings are not counted, so read it with the unassigned count',
        'table': {f'{mo}/{m}/{b}': table[(mo, m, b)] for mo in MODES for m in METHODS for b in LEVELS},
        'tests': {f'{mo}/{b}': tests[(mo, b)] for mo in MODES for b in KEY_BUDGETS},
        'change_10000_to_50000': changes, 'fixed_vs_weekly': {str(b): modes[b] for b in KEY_BUDGETS},
        'room_change_lower_bound': bound, 'lower_bound_rows': bounds, 'convergence_weekly': convergence,
    }
    (HERE / 'summary.json').write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding='utf-8')
    (HERE / 'report.md').write_text(report(table, tests, changes, modes, bound, bounds, convergence, checked), encoding='utf-8')
    (HERE / 'convergence.svg').write_text(svg(table), encoding='utf-8')
    print(f'runs {len(runs)}, trace checks {checked}, lower bound {bound}')
    for mode in MODES:
        print(mode)
        for m in METHODS:
            print(f'  {m:6}', '  '.join(f"{table[(mode, m, b)]['mean_lab_hours']:7.1f}({table[(mode, m, b)]['all_assigned_runs']:2})" for b in LEVELS))


if __name__ == '__main__':
    main()
