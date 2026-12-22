import Cocoa

let width: CGFloat = 600
let height: CGFloat = 400
let rep = NSBitmapImageRep(
    bitmapDataPlanes: nil,
    pixelsWide: Int(width),
    pixelsHigh: Int(height),
    bitsPerSample: 8,
    samplesPerPixel: 4,
    hasAlpha: true,
    isPlanar: false,
    colorSpaceName: .deviceRGB,
    bytesPerRow: 0,
    bitsPerPixel: 0
)!

NSGraphicsContext.saveGraphicsState()
let ctx = NSGraphicsContext(bitmapImageRep: rep)!
NSGraphicsContext.current = ctx

// 宣纸底色 #F5F0E6
NSColor(red: 0.961, green: 0.941, blue: 0.902, alpha: 1.0).setFill()
NSRect(x: 0, y: 0, width: width, height: height).fill()

// 古铜金细框 #D7C7A8
let borderPath = NSBezierPath(roundedRect: NSRect(x: 16, y: 16, width: width - 32, height: height - 32), xRadius: 10, yRadius: 10)
NSColor(red: 0.843, green: 0.780, blue: 0.659, alpha: 0.85).setStroke()
borderPath.lineWidth = 1.2
borderPath.stroke()

// 顶部标题：遁言
let titleStyle = NSMutableParagraphStyle()
titleStyle.alignment = .center
let titleFont = NSFont(name: "Songti SC Bold", size: 22) ?? NSFont.systemFont(ofSize: 22, weight: .bold)
let titleAttr: [NSAttributedString.Key: Any] = [
    .font: titleFont,
    .foregroundColor: NSColor(red: 0.118, green: 0.110, blue: 0.102, alpha: 1.0),
    .paragraphStyle: titleStyle,
    .kern: 4.0,
]
NSString(string: "遁 言").draw(in: NSRect(x: 0, y: 332, width: width, height: 34), withAttributes: titleAttr)

// 副标题提示
let subFont = NSFont(name: "PingFang SC", size: 13) ?? NSFont.systemFont(ofSize: 13)
let subAttr: [NSAttributedString.Key: Any] = [
    .font: subFont,
    .foregroundColor: NSColor(red: 0.424, green: 0.392, blue: 0.349, alpha: 1.0),
    .paragraphStyle: titleStyle,
]
NSString(string: "将左侧「遁言」拖入右侧「应用程序」文件夹即可完成安装").draw(in: NSRect(x: 0, y: 302, width: width, height: 22), withAttributes: subAttr)

// 中央古铜金向右指引箭头 (y ≈ 195，对应 Finder 坐标 y = 205)
let arrowColor = NSColor(red: 0.659, green: 0.545, blue: 0.349, alpha: 0.9)
arrowColor.setStroke()
arrowColor.setFill()

let line = NSBezierPath()
line.move(to: NSPoint(x: 252, y: 195))
line.line(to: NSPoint(x: 338, y: 195))
line.lineWidth = 2.6
line.lineCapStyle = .round
line.stroke()

let head = NSBezierPath()
head.move(to: NSPoint(x: 348, y: 195))
head.line(to: NSPoint(x: 332, y: 205))
head.line(to: NSPoint(x: 332, y: 185))
head.close()
head.fill()

// 底部版本说明
let footFont = NSFont(name: "PingFang SC", size: 11) ?? NSFont.systemFont(ofSize: 11)
let footAttr: [NSAttributedString.Key: Any] = [
    .font: footFont,
    .foregroundColor: NSColor(red: 0.55, green: 0.50, blue: 0.44, alpha: 1.0),
    .paragraphStyle: titleStyle,
]
NSString(string: "Dunyan v1.0.0 · 原生 macOS 离线桌面应用").draw(in: NSRect(x: 0, y: 28, width: width, height: 18), withAttributes: footAttr)

NSGraphicsContext.restoreGraphicsState()

let pngData = rep.representation(using: .png, properties: [:])!
try! pngData.write(to: URL(fileURLWithPath: "/Users/pony/20261218 加密发送器/build/macos/dmg_background.png"))
print("OK_BG")
