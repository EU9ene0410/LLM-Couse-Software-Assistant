"""Draw the workbench's code and check marks at each macOS icon resolution."""
from pathlib import Path
import subprocess
import tempfile

import AppKit as ns


def color(rgb):
    return ns.NSColor.colorWithSRGBRed_green_blue_alpha_(
        (rgb >> 16) / 255, (rgb >> 8 & 255) / 255, (rgb & 255) / 255, 1)


def stroke(points, width, rgb):
    line = ns.NSBezierPath.bezierPath()
    line.setLineJoinStyle_(ns.NSRoundLineJoinStyle)
    line.setLineCapStyle_(ns.NSRoundLineCapStyle)
    line.setLineWidth_(width)
    line.moveToPoint_(points[0])
    for point in points[1:]:
        line.lineToPoint_(point)
    color(rgb).setStroke()
    line.stroke()


def render(size):
    bitmap = ns.NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
        None, size, size, 8, 4, True, False, ns.NSDeviceRGBColorSpace, 0, 0)
    ns.NSGraphicsContext.saveGraphicsState()
    try:
        ns.NSGraphicsContext.setCurrentContext_(ns.NSGraphicsContext.graphicsContextWithBitmapImageRep_(bitmap))
        transform = ns.NSAffineTransform.transform()
        transform.scaleBy_(size / 1024)
        transform.concat()
        tile = ns.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(((99, 99), (826, 826)), 189, 189)
        gradient = ns.NSGradient.alloc().initWithStartingColor_endingColor_(color(0x245770), color(0x0C1B31))
        gradient.drawInBezierPath_angle_(tile, -65)
        stroke([(367, 692), (229, 561), (367, 430)], 65, 0xECFCFF)
        stroke([(657, 692), (795, 561), (657, 430)], 65, 0xECFCFF)
        stroke([(566, 754), (458, 368)], 65, 0x72F4CF)
        seal = ns.NSBezierPath.bezierPathWithOvalInRect_(((610, 122), (268, 268)))
        color(0x62E5BF).setFill()
        seal.fill()
        stroke([(674, 257), (724, 210), (814, 305)], 36, 0x0F3D48)
    finally:
        ns.NSGraphicsContext.restoreGraphicsState()
    return bytes(bitmap.representationUsingType_properties_(ns.NSBitmapImageFileTypePNG, {}))


def make_icon(work: Path):
    icon = work / "SWEAssistant.icns"
    with tempfile.TemporaryDirectory(dir=work, suffix=".iconset") as folder:
        for size in (16, 32, 128, 256, 512):
            for scale in (1, 2):
                suffix = "@2x" if scale == 2 else ""
                path = Path(folder) / f"icon_{size}x{size}{suffix}.png"
                path.write_bytes(render(size * scale))
        subprocess.run(["/usr/bin/iconutil", "-c", "icns", folder, "-o", str(icon)], check=True)
    return str(icon)
