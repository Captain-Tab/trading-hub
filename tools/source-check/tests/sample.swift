import AppKit
import PDFKit

let folder = URL(fileURLWithPath: CommandLine.arguments[1])
let bounds = CGRect(x: 0, y: 0, width: 950, height: 250)
let image = NSImage(size: bounds.size)
func draw(_ text: String) {
    NSColor.white.setFill()
    bounds.fill()
    (text as NSString).draw(at: CGPoint(x: 40, y: 70), withAttributes: [
        .font: NSFont.systemFont(ofSize: 65), .foregroundColor: NSColor.black
    ])
}
image.lockFocus()
draw("交易记录  Market 2026")
image.unlockFocus()
let bitmap = NSBitmapImageRep(data: image.tiffRepresentation!)!
try bitmap.representation(using: .png, properties: [:])!.write(to: folder.appendingPathComponent("shot.png"))
var box = bounds
let pdf = CGContext(folder.appendingPathComponent("report.pdf") as CFURL, mediaBox: &box, nil)!
for i in 0...1 {
    pdf.beginPDFPage(nil)
    NSGraphicsContext.current = NSGraphicsContext(cgContext: pdf, flipped: false)
    if i == 0 { draw("Report 1234") }
    else { pdf.draw(bitmap.cgImage!, in: box) }
    NSGraphicsContext.current = nil
    pdf.endPDFPage()
}
pdf.closePDF()
let mixed = CGContext(folder.appendingPathComponent("mixed.pdf") as CFURL, mediaBox: &box, nil)!
mixed.beginPDFPage(nil)
NSGraphicsContext.current = NSGraphicsContext(cgContext: mixed, flipped: false)
draw("Report")
mixed.draw(bitmap.cgImage!, in: CGRect(x: 300, y: 10, width: 630, height: 210))
NSGraphicsContext.current = nil
mixed.endPDFPage()
mixed.closePDF()
let doc = PDFDocument(url: folder.appendingPathComponent("report.pdf"))!
_ = doc.write(to: folder.appendingPathComponent("locked.pdf"), withOptions: [.userPasswordOption: "fixture", .ownerPasswordOption: "owner"])
