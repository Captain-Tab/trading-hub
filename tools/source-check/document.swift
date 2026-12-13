import CoreML
import PDFKit
import Vision

struct Output: Encodable {
    var pages: [String] = []
    var missing: [String] = []
    var active = false
}

final class Objects {
    var visited = Set<OpaquePointer>()
    var active = false
    var incomplete = false
    let keys: Set<String> = ["AA","OpenAction","JS","JavaScript","Launch","EmbeddedFiles",
                             "EF","AF","RichMediaContent","XFA","SubmitForm","ImportData"]
    func walk(_ object: CGPDFObjectRef, depth: Int) {
        guard depth < 80, visited.count < 100000 else { incomplete = true; return }
        if !visited.insert(object).inserted { return }
        var dict: CGPDFDictionaryRef?
        var array: CGPDFArrayRef?
        var stream: CGPDFStreamRef?
        var name: UnsafePointer<CChar>?
        if CGPDFObjectGetValue(object, .dictionary, &dict), let d = dict {
            visit(d, depth: depth)
        } else if CGPDFObjectGetValue(object, .array, &array), let a = array {
            for i in 0..<CGPDFArrayGetCount(a) {
                var child: CGPDFObjectRef?
                if CGPDFArrayGetObject(a, i, &child), let value = child {
                    walk(value, depth: depth+1)
                } else { incomplete = true }
            }
        } else if CGPDFObjectGetValue(object, .stream, &stream), let s = stream,
                  let d = CGPDFStreamGetDictionary(s) {
            visit(d, depth: depth)
        } else if CGPDFObjectGetValue(object, .name, &name), let n = name,
                  keys.contains(String(cString: n)) || String(cString: n) == "EmbeddedFile" {
            active = true
        }
    }
    func visit(_ dict: CGPDFDictionaryRef, depth: Int) {
        CGPDFDictionaryApplyBlock(dict, { key, value, _ in
            if self.keys.contains(String(cString: key)) { self.active = true }
            self.walk(value, depth: depth+1)
            return !self.active && !self.incomplete
        }, nil)
    }
}

func recognize(_ image: CGImage) -> String? {
    let request = VNRecognizeTextRequest()
    if #available(macOS 14, *) {
        for device in MLComputeDevice.allComputeDevices {
            if case .cpu = device { request.setComputeDevice(device, for: .main) }
        }
    }
    request.recognitionLanguages = ["zh-Hans", "en-US"]
    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = false
    do {
        try VNImageRequestHandler(cgImage: image, options: [:]).perform([request])
        let lines = request.results?.compactMap { $0.topCandidates(1).first?.string } ?? []
        return lines.isEmpty ? nil : lines.joined(separator: "\n")
    } catch { return nil }
}

func inspect(_ data: Data) -> Output {
    var output = Output()
    if !data.starts(with: Data("%PDF-".utf8)) {
        guard let source = CGImageSourceCreateWithData(data as CFData, nil),
              CGImageSourceGetCount(source) == 1,
              let props = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [String:Any],
              let w = props[kCGImagePropertyPixelWidth as String] as? Int,
              let h = props[kCGImagePropertyPixelHeight as String] as? Int,
              w > 0, h > 0, w <= 32000000 / h,
              let image = CGImageSourceCreateImageAtIndex(source, 0, nil),
              let text = recognize(image) else { return Output(missing: ["image:1"]) }
        return Output(pages: [text])
    }
    guard let doc = PDFDocument(data: data), !doc.isEncrypted, doc.pageCount > 0,
          let catalog = doc.documentRef?.catalog else { return Output(missing: ["pdf"]) }
    let objects = Objects()
    objects.visit(catalog, depth: 0)
    if objects.active { return Output(active: true) }
    if objects.incomplete || doc.pageCount > 100 { return Output(missing: ["objects-or-pages"]) }
    for index in 0..<doc.pageCount {
        autoreleasepool {
            let id = "page:\(index+1)"
            guard let page = doc.page(at: index) else {
                output.missing.append(id)
                output.pages.append("")
                return
            }
            let bounds = page.bounds(for: .mediaBox)
            let size = bounds.size
            var text = page.string ?? ""
            if size.width > 0 && size.height > 0 && size.width <= 10000 && size.height <= 10000 {
                let scale = min(3, 2400/max(size.width, size.height))
                let thumb = page.thumbnail(of: NSSize(width: size.width*scale, height: size.height*scale), for: .mediaBox)
                if let image = thumb.cgImage(forProposedRect: nil, context: nil, hints: nil),
                   let recognized = recognize(image) {
                    text += "\n" + recognized
                } else { output.missing.append(id) }
            } else { output.missing.append(id) }
            output.pages.append(text)
        }
    }
    return output
}

let input = FileHandle.standardInput.readDataToEndOfFile()
FileHandle.standardOutput.write(try JSONEncoder().encode(inspect(input)))
