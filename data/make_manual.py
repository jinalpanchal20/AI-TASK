"""Create the sample manual. The machine is fictional and every page says DEMO: python -m data.make_manual"""
from __future__ import annotations

from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer

from core.config import BASE_DIR

PATH = BASE_DIR / "data" / "DEMO_Labelling_Machine_Manual.pdf"

PAGES: list[tuple[str, list[str]]] = [
    ("1. About this demo document", [
        "This manual describes the DEMO-LX100, a fictional automatic sticker labelling machine. It was written only to "
        "demonstrate the support chatbot. It is not a Maharshi product and the values are not real specifications.",
        "The DEMO-LX100 applies self-adhesive labels to round bottles. Its main parts are the infeed conveyor, the bottle "
        "spacer, the label dispenser, the wrap-around station, the control panel and the outfeed conveyor."]),
    ("2. Applications", [
        "The DEMO-LX100 is suitable for round bottles and jars made of PET, HDPE or glass. Typical applications are "
        "beverages, edible oil, pharmaceutical syrup, cosmetics and household chemicals.",
        "The DEMO-LX100 is not suitable for flat, oval or square containers. It cannot apply shrink sleeves or wet glue labels.",
        "Demo values: container diameter 30 mm to 100 mm. Label height 20 mm to 140 mm. Maximum speed 120 bottles per minute, "
        "depending on the bottle and label size."]),
    ("3. Safety", [
        "Only trained operators may use the machine. Keep the safety guards closed while the machine is running.",
        "Press the red emergency stop button to stop the machine in a dangerous situation. Isolate the main power supply before "
        "cleaning or maintenance.",
        "If there is smoke, a burning smell or an electric shock, stop using the machine, keep people away and contact the "
        "Service Team. Operators must not open the electrical panel."]),
    ("4. Daily start-up and cleaning", [
        "Daily start-up: check that the guards are closed, check that the label roll is loaded, switch on the main power, "
        "select the recipe on the control panel, and run five bottles as a test before starting production.",
        "Daily cleaning: isolate the power, remove dust and label pieces from the conveyor, and wipe the label sensor with a dry "
        "soft cloth. Do not use solvent on the label sensor.",
        "Weekly maintenance: clean adhesive from the rubber pressing roller and check the conveyor belt for wear."]),
    ("5. Troubleshooting", [
        "Labels are applied with wrinkles. Possible causes: dirty rubber pressing roller, or conveyor speed not matched with the "
        "label dispenser speed. Action: clean the rubber pressing roller and select the correct recipe for the bottle size.",
        "Label sensor does not detect labels. Possible causes: dust on the label sensor, or the sensor was not taught after a "
        "label change. Action: wipe the label sensor with a dry soft cloth and run the Sensor Teach function from the control panel.",
        "Label position is not straight. Possible cause: the bottle guide rails are too wide. Action: set the guide rails so the "
        "bottle moves freely without leaning.",
        "Error code E05 means that the safety guard is open. Action: close the guard and press Reset on the control panel.",
        "Error code E12 means that the label roll is finished. Action: load a new label roll and press Reset.",
        "For any problem not listed on this page, contact the Service Team. Do not attempt other repairs."]),
    ("6. Spare parts list (demo part numbers)", [
        "Label gap sensor: DEMO-SP-01. Rubber pressing roller: DEMO-SP-02. Timing belt: DEMO-SP-03. Conveyor belt: DEMO-SP-04. "
        "Servo motor for label dispenser: DEMO-SP-05.",
        "To request spare parts, give the machine model, the serial number, the part number and the quantity. The serial number "
        "is printed on the name plate at the back of the machine. Prices are not included in this manual."]),
]


def _stamp(canvas: Canvas, doc: SimpleDocTemplate) -> None:
    canvas.saveState()
    canvas.setFillColor(colors.Color(0.85, 0.2, 0.2, alpha=0.10))
    canvas.setFont("Helvetica-Bold", 130)
    canvas.translate(A4[0] / 2, A4[1] / 2)
    canvas.rotate(45)
    canvas.drawCentredString(0, -40, "DEMO")
    canvas.restoreState()
    canvas.setFont("Helvetica", 8)
    canvas.drawString(55, 30, "DEMO DOCUMENT - fictional machine - not real Maharshi data")
    canvas.drawRightString(A4[0] - 55, 30, f"Page {doc.page}")


def build(path: Path = PATH) -> Path:
    styles = getSampleStyleSheet()
    story: list = [Paragraph("DEMO-LX100 Sticker Labelling Machine - Operator Manual (DEMO)", styles["Title"]), Spacer(1, 12)]
    for i, (title, paragraphs) in enumerate(PAGES):
        if i:
            story.append(PageBreak())
        story.append(Paragraph(title, styles["Heading1"]))
        for p in paragraphs:
            story += [Paragraph(p, styles["BodyText"]), Spacer(1, 8)]
    SimpleDocTemplate(str(path), pagesize=A4, title="DEMO-LX100 Manual (DEMO)").build(story, onFirstPage=_stamp, onLaterPages=_stamp)
    return path


if __name__ == "__main__":
    print(build())
