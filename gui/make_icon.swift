// Build the macOS icon and, optionally, the fallback artwork for generated games.
//   xcrun swift gui/make_icon.swift out.icns [out.png]
import AppKit

let out = URL(fileURLWithPath: CommandLine.arguments[1])
let repo = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
let logo = NSImage(contentsOf: repo.appendingPathComponent("docs/gamepad.svg"))!
let iconset = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString + ".iconset")
try FileManager.default.createDirectory(at: iconset, withIntermediateDirectories: false)
defer { try? FileManager.default.removeItem(at: iconset) }

func render(_ pixels: Int) -> Data {
    let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: pixels, pixelsHigh: pixels, bitsPerSample: 8,
                               samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB,
                               bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.saveGraphicsState()
    let context = NSGraphicsContext(bitmapImageRep: rep)!
    context.imageInterpolation = .high
    NSGraphicsContext.current = context
    let size = CGFloat(pixels)
    let inset = round(size * 0.095)
    let box = NSRect(x: inset, y: inset, width: size - 2*inset, height: size - 2*inset)
    let tile = NSBezierPath(roundedRect: box, xRadius: size * 0.182, yRadius: size * 0.182)
    NSGraphicsContext.saveGraphicsState()
    let shadow = NSShadow()
    shadow.shadowColor = NSColor.black.withAlphaComponent(0.26)
    shadow.shadowOffset = NSSize(width: 0, height: -size * 0.022)
    shadow.shadowBlurRadius = size * 0.035
    shadow.set()
    NSColor.white.setFill()
    tile.fill()
    NSGraphicsContext.restoreGraphicsState()
    let blue = NSColor(srgbRed: 0.73, green: 0.88, blue: 1, alpha: 1)
    NSGradient(starting: blue, ending: .white)!.draw(in: tile, angle: 90)
    let margin = round(size * (pixels < 64 ? 0.12 : 0.145))
    logo.draw(in: NSRect(x: margin, y: margin, width: size-2*margin, height: size-2*margin))
    NSGraphicsContext.restoreGraphicsState()
    return rep.representation(using: .png, properties: [:])!
}

for base in [16, 32, 128, 256, 512] {
    try render(base).write(to: iconset.appendingPathComponent("icon_\(base)x\(base).png"))
    try render(base * 2).write(to: iconset.appendingPathComponent("icon_\(base)x\(base)@2x.png"))
}
if CommandLine.arguments.count > 2 {
    try render(512).write(to: URL(fileURLWithPath: CommandLine.arguments[2]))
}
let process = Process()
process.executableURL = URL(fileURLWithPath: "/usr/bin/iconutil")
process.arguments = ["-c", "icns", iconset.path, "-o", out.path]
try process.run()
process.waitUntilExit()
exit(process.terminationStatus)
