import EventKit
import Foundation

func stop(_ message: String) -> Never {
    FileHandle.standardError.write(Data((message + "\n").utf8))
    exit(1)
}

guard CommandLine.arguments.count == 8 else {
    stop("Run this helper through scripts/calendar_note.py.")
}
let args = CommandLine.arguments
var localCalendar = Calendar(identifier: .gregorian)
localCalendar.timeZone = .current
let formatter = DateFormatter()
formatter.calendar = localCalendar
formatter.timeZone = localCalendar.timeZone
formatter.locale = Locale(identifier: "en_US_POSIX")
formatter.dateFormat = "yyyy-MM-dd"
guard let day = formatter.date(from: args[2]),
      let saturday = formatter.date(from: args[3]),
      let end = localCalendar.date(byAdding: .day, value: 1, to: day),
      let monday = localCalendar.date(byAdding: .day, value: 2, to: saturday) else {
    stop("Invalid dates for the weekend note.")
}

let store = EKEventStore()
if EKEventStore.authorizationStatus(for: .event) != .fullAccess {
    let completed = DispatchSemaphore(value: 0)
    store.requestFullAccessToEvents { _, _ in completed.signal() }
    guard completed.wait(timeout: .now() + 30) == .success,
          EKEventStore.authorizationStatus(for: .event) == .fullAccess else {
        stop("Calendar access is required. Run python3 scripts/calendar_note.py --apply in Terminal and allow access in macOS Privacy & Security → Calendars.")
    }
}

let target: EKCalendar
if args[1].isEmpty {
    guard let defaultCalendar = store.defaultCalendarForNewEvents, defaultCalendar.allowsContentModifications else {
        stop("No writable default calendar. Pass an exact calendar name with --calendar.")
    }
    target = defaultCalendar
} else {
    let matches = store.calendars(for: .event).filter { $0.title == args[1] && $0.allowsContentModifications }
    guard matches.count == 1, let match = matches.first else {
        stop("--calendar must identify exactly one writable calendar.")
    }
    target = match
}

let marker = "SkiPlan weekend " + args[3]
let query = store.predicateForEvents(withStart: saturday, end: monday, calendars: [target])
let matches = store.events(matching: query).filter { $0.notes?.components(separatedBy: "\n").first == marker }
guard matches.count <= 1 else {
    stop("Multiple SkiPlan notes exist for this weekend in the selected calendar.")
}
let event = matches.first ?? EKEvent(eventStore: store)
event.calendar = target
event.title = args[4]
event.location = args[5]
event.isAllDay = true
event.startDate = day
event.endDate = end
event.notes = args[6]
event.url = URL(string: args[7])
if target.supportedEventAvailabilities.contains(.free) {
    event.availability = .free
}
do {
    try store.save(event, span: .thisEvent)
    let action = matches.isEmpty ? "Added" : "Updated"
    print("\(action) \(args[2]) · \(args[4]) in \(target.title).")
} catch {
    stop("Calendar rejected the note: \(error.localizedDescription)")
}
