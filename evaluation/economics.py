"""Пересчёт по CSV основного эксперимента. Запуск из корня проекта."""
import argparse
import csv
import json
from math import floor
from pathlib import Path

# Снимок входных параметров docs/TIB-server.xlsx на 27.12.2026.
FX = 81.904
DAYS, HOURS = 22, 8
TARGET = 10 * (250 / 25) * DAYS
PEAK, UTIL = 2, .8
PRICE, MONTHS, SPACE, SERVICE = 504160, 36, 1000, 2000
KWH, IDLE, BUSY, COOLING = 12.08, .08, .55, 1.2
INPUT_SPEED, OUTPUT_SPEED, SPEED_SHARE = 7924.12, 243.25, .7
PER_CALL, PER_RUN = .1, .02
COMMON_FIXED, COMMON_UNIT = 0, 0
MODELS = {
    'amazon/nova-micro-v1': 'Nova Micro',
    'amazon/nova-lite-v1': 'Nova Lite',
    'openai/gpt-oss-20b': 'GPT-OSS-20B',
}


def calculate():
    with open('runs.csv', encoding='utf-8-sig', newline='') as f:
        rows = list(csv.DictReader(f))
    cases = {r['tender_number'] for r in json.loads(
        Path('fixtures/checkpoint_2/tenders.json').read_text(encoding='utf-8'))}
    if (len(rows) != len(cases)*len(MODELS) or
        {(r['requested_model'], r['case_id']) for r in rows} !=
            {(m, c) for m in MODELS for c in cases}):
        raise ValueError('Нужен полный набор, одна строка на пару модель–закупка')
    rates = {}
    for model, name in MODELS.items():
        group = [r for r in rows if r['requested_model'] == model]
        solved = sum(r['outcome'] == 'success' for r in group)
        if any(not r[k] for r in group for k in ('cost_usd', 'input', 'output')):
            raise ValueError(f'{name} — неполные данные о расходах')
        cost = sum(float(r['cost_usd']) for r in group) * FX
        if not solved:
            raise ValueError(f'{name} — {cost:.6f} ₽, нет решений для сравнения')
        rates[name] = cost / solved + COMMON_UNIT
        print(f'{name}   {solved}/{len(group)}   {cost:.6f} ₽ за набор   '
              f'{rates[name]:.9f} ₽/решение   {COMMON_FIXED+rates[name]*TARGET:.2f} ₽/мес.')
        if model == 'openai/gpt-oss-20b':
            tokens_in, tokens_out, calls = (
                sum(int(r[k]) for r in group) for k in ('input', 'output', 'calls'))
            seconds = ((tokens_in/INPUT_SPEED + tokens_out/OUTPUT_SPEED)/SPEED_SHARE
                       + PER_CALL*calls + PER_RUN*len(group)) / solved
    capacity = floor(DAYS * HOURS * 3600 * UTIL / PEAK / seconds)
    fixed = PRICE/MONTHS + SPACE + SERVICE + IDLE*DAYS*HOURS*KWH*COOLING + COMMON_FIXED
    unit = (BUSY-IDLE)*seconds/3600*KWH*COOLING + COMMON_UNIT
    print(f'Станция   {seconds:.4f} с/решение   предел {capacity} решений/мес.   '
          f'{fixed:.4f} ₽/мес. + {unit:.9f} ₽/решение')
    for n in (TARGET, capacity):
        if n <= capacity:
            print(f'{n:g} решений — {fixed+n*unit:.2f} ₽ на станции')
    for name, rate in rates.items():
        if rate <= unit:
            print(name, '— нет положительного пересечения со станцией')
        else:
            cross = (fixed-COMMON_FIXED)/(rate-unit)
            print(name, f'— равенство при {cross:.1f} решениях',
                  '(вне мощности)' if cross > capacity else '(в пределах мощности)')
    return rates, fixed, unit, capacity


def plot(rates, fixed, unit, capacity):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.ticker import FuncFormatter

    def fmt(x, pos=None):
        return f'{x:,.0f}'.replace(',', ' ')

    ink, gray = '#162d45', '#51677b'
    colors = ['#047560', '#8e4ba7', '#2264be']
    plt.rcParams.update({'text.color': ink, 'axes.labelcolor': ink,
                         'xtick.color': gray, 'ytick.color': gray, 'font.size': 11})
    fig = plt.figure(figsize=(13, 7.5))
    ax = fig.add_axes([.095, .15, .86, .65])
    fig.text(.095, .921, 'Подбор подрядчиков  /  Расходы за месяц', size=21, weight='bold')
    fig.text(.095, .865, 'Три модели через API и одна локальная станция с RTX 4090     •     27 декабря 2026', color=gray)
    end = max(capacity, TARGET)*1.12
    inset = ax.inset_axes([.17, .245, .65, .43])
    for chart in (ax, inset):
        chart.set_xlim(0, end)
        chart.set_ylim(bottom=0)
        chart.grid(axis='y', color='#dde6ed', lw=.8)
        chart.set_axisbelow(True)
        chart.spines[:].set_color('#d6e0e9')
        chart.tick_params(length=0, pad=6)
        chart.yaxis.set_major_formatter(FuncFormatter(fmt))
        chart.xaxis.set_major_formatter(FuncFormatter(fmt))
        for x in (TARGET, capacity):
            chart.axvline(x, color=gray, ls=(0, (3, 4)), lw=1.1)
        for (name, rate), color in zip(rates.items(), colors):
            chart.plot([0, end], [COMMON_FIXED, COMMON_FIXED+end*rate],
                       color=color, lw=2.4, label=name+' · API')
    ax.set_ylim(0, max(fixed+unit*capacity, COMMON_FIXED+max(rates.values())*end)*1.16)
    inset.set_ylim(0, (COMMON_FIXED+max(rates.values())*end)*1.1)
    inset.tick_params(labelsize=9)
    inset.set_title('Только API  ·  увеличенный масштаб, ₽/мес.', loc='left', fontsize=11, color=gray)
    ax.plot([0, capacity], [fixed, fixed+capacity*unit], color='#c04e22',
            lw=3, marker='o', markevery=[1], label='GPT-OSS-20B · свой сервер')
    ax.scatter(0, COMMON_FIXED, s=35, c=ink, clip_on=False, zorder=6)
    for name, rate in rates.items():
        if rate > unit:
            x = (fixed-COMMON_FIXED)/(rate-unit)
            if 0 < x <= capacity:
                ax.scatter(x, fixed+unit*x, color=ink, zorder=6)
    for x, label, align in [(TARGET, 'Пилот', 'left'), (capacity, 'Предел станции', 'right')]:
        ax.text(x, .935, ' '+label+'  '+fmt(x)+' ', transform=ax.get_xaxis_transform(),
                ha=align, color=ink, weight='bold', backgroundcolor='white')
    ax.set_ylabel('Полные расходы, ₽/мес.', labelpad=10)
    ax.set_xlabel('Решённые задачи за месяц', labelpad=10)
    ax.legend(loc='lower center', bbox_to_anchor=(.5, 1), frameon=False, ncol=4, fontsize=10)
    fig.savefig('docs/monthly-cost.png', dpi=155)
    plt.close(fig)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plot', action='store_true', help='Обновить график с помощью matplotlib')
    args = parser.parse_args()
    result = calculate()
    if args.plot:
        plot(*result)
