import io
import pathlib

import matplotlib
from reportlab.graphics.shapes import Drawing, Line, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

FONTS = pathlib.Path(matplotlib.get_data_path()) / 'fonts' / 'ttf'
pdfmetrics.registerFont(TTFont('DV', str(FONTS / 'DejaVuSans.ttf')))
pdfmetrics.registerFont(TTFont('DVB', str(FONTS / 'DejaVuSans-Bold.ttf')))
DARK, GRAY, LINE = colors.HexColor('#1b2129'), colors.HexColor('#5a6571'), colors.HexColor('#d5dae0')
RED, BLUE, LIGHT = colors.HexColor('#c2392b'), colors.HexColor('#9fb0c2'), colors.HexColor('#f4f5f7')
TITLE = ParagraphStyle('t', fontName='DVB', fontSize=18, leading=23, textColor=DARK)
H2 = ParagraphStyle('h', fontName='DVB', fontSize=11.5, leading=15, textColor=DARK, spaceBefore=12, spaceAfter=5)
TEXT = ParagraphStyle('p', fontName='DV', fontSize=9, leading=13, textColor=DARK)
SMALL = ParagraphStyle('m', parent=TEXT, fontSize=7.5, leading=10, textColor=GRAY)


def chart(team_rows, threshold):
    width, height, bottom = 480, 150, 18
    d = Drawing(width, height)
    highest = max([float(z['coefficient']) for z in team_rows] + [1.5])
    y = lambda v: bottom + v / highest * (height - bottom - 14)
    for v in (0.5, 1.0):
        d.add(Line(24, y(v), width, y(v), strokeColor=LINE, strokeWidth=.6))
        d.add(String(0, y(v) - 3, f'{v:.1f}', fontName='DV', fontSize=7.5, fillColor=GRAY))
    step = (width - 30) / max(1, len(team_rows))
    for i, z in enumerate(team_rows):
        v, x = float(z['coefficient']), 30 + i * step + step * .22
        d.add(Rect(x, bottom, step * .56, y(v) - bottom, fillColor=RED if z['flagged'] else BLUE, strokeColor=None))
        d.add(String(x + step * .28, y(v) + 3, f'{v:.2f}', fontName='DVB', fontSize=8.5, fillColor=DARK, textAnchor='middle'))
        d.add(String(x + step * .28, 5, f"Team {z['team']}", fontName='DV', fontSize=8, fillColor=DARK, textAnchor='middle'))
    d.add(Line(24, y(threshold), width, y(threshold), strokeColor=RED, strokeWidth=1, strokeDashArray=[4, 3]))
    d.add(String(width, y(threshold) + 3, f'threshold {threshold:.2f}', fontName='DV', fontSize=7.5, fillColor=RED, textAnchor='end'))
    return d


def table_name(header, body, widths, highlighted=()):
    t = Table([header] + body, colWidths=[s * mm for s in widths], repeatRows=1)
    style = [('FONT', (0, 0), (-1, 0), 'DVB', 8), ('FONT', (0, 1), (-1, -1), 'DV', 8), ('TEXTCOLOR', (0, 0), (-1, -1), DARK),
             ('BACKGROUND', (0, 0), (-1, 0), LIGHT), ('LINEBELOW', (0, 0), (-1, -1), .4, LINE),
             ('ALIGN', (1, 0), (-1, -1), 'RIGHT'), ('TOPPADDING', (0, 0), (-1, -1), 4), ('BOTTOMPADDING', (0, 0), (-1, -1), 4)]
    for i in highlighted:
        style += [('TEXTCOLOR', (0, i + 1), (-1, i + 1), RED), ('FONT', (0, i + 1), (-1, i + 1), 'DVB', 8)]
    t.setStyle(TableStyle(style))
    return t


def difference(current, earlier):
    if current is None or earlier is None or not earlier:
        return '–'
    r = float(current) - float(earlier)
    return f'{r:+.1f}'.replace('.0', '')


def build(r, centre, carrier_rows):
    k, p = r['kpi'], r['previous']
    buffer = io.BytesIO()
    period = r['month'].strftime('%B %Y')
    el = [Paragraph(f'Monthly report · {period}', TITLE), Paragraph(centre, SMALL), Spacer(1, 8),
          Paragraph('Key figures', H2),
          table_name(['', period, 'Change vs previous month'],
                     [['Average stay on site [min]', k['stay'], difference(k['stay'], p['stay'])],
                      ['   waiting in the yard', k['waiting'], difference(k['waiting'], p['waiting'])],
                      ['   preparation at the dock', k['preparation'], difference(k['preparation'], p['preparation'])],
                      ['   loading / unloading', k['handling'], difference(k['handling'], p['handling'])],
                      ['Bookings', k['bookings'], difference(k['bookings'], p['bookings'])],
                      ['No-show [%]', k['no_show_rate'], difference(k['no_show_rate'], p['no_show_rate'])],
                      ['Arrivals before 9:00 [%]', k['peak'], difference(k['peak'], p['peak'])]], [80, 40, 50]),
          Paragraph('Team efficiency coefficient (measured time / expected time)', H2), chart(r['teams'], r['threshold']),
          Spacer(1, 6),
          table_name(['Team', 'Operations', 'Coefficient', 'Preparation', 'Min / pallet', 'Main downtime reason'],
                     [[z['team'], z['operations'], f"{z['coefficient']:.2f}", f"{z['preparation']} min", z['per_pallet'],
                       f"{z['reason']} ({z['reason_share']}%)" if z['reason_share'] else '–'] for z in r['teams']],
                     [16, 24, 24, 26, 26, 56], [i for i, z in enumerate(r['teams']) if z['flagged']])]
    for w in r['findings']:
        el += [Paragraph(f"Team {w['team']}: why {w['slower']}% slower?", H2),
               Paragraph(f"Preparation takes {w['preparation']} min (other teams {w['expected_preparation']} min) and one pallet "
                         f"{w['per_pallet']} min (others {w['expected_per_pallet']} min). {w['afternoon_share']}% of the delayed "
                         f"operations fall on the afternoon shift. Main downtime reason: {w['reason'].lower()} "
                         f"({w['reason_share']}% of reports).", TEXT),
               Spacer(1, 4), Paragraph(f"<b>Recommendation:</b> {w['recommendation']}", TEXT)]
    el += [Paragraph('Carriers with most no-shows', H2),
           table_name(['Carrier', 'Country', 'Bookings', 'No-show', 'Late > 30 min', 'Avg. stay'],
                      [[c['carrier'], c['country'], c['bookings'], c['no_show'],
                        f"{c['late_share']}%" if c['late_share'] is not None else '–', f"{c['stay'] or '–'} min"] for c in carrier_rows[:4]],
                      [58, 20, 24, 22, 28, 22]),
           Spacer(1, 8), Paragraph('Statistics are calculated per team, never per person.', SMALL)]

    def footer(c, d):
        c.setFont('DV', 7.5)
        c.setFillColor(GRAY)
        c.drawString(18 * mm, 10 * mm, 'DockFlow')
        c.drawRightString(A4[0] - 18 * mm, 10 * mm, f'{d.page}')

    SimpleDocTemplate(buffer, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=18 * mm,
                      title=f'DockFlow monthly report {period}', author='DockFlow').build(el, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()
