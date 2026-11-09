import Foundation

/// UI language, mirrored from the service's `ai.language` setting ("zh" or "en").
/// The same setting tells session AIs which language to write task cards in.
enum AppLanguage {
    static let key = "tasktrace.language"

    static var isEnglish: Bool {
        if let stored = UserDefaults.standard.string(forKey: key) { return stored == "en" }
        return !(Locale.preferredLanguages.first ?? "en").hasPrefix("zh")
    }
}

/// Chinese and English text side by side at the call site.
func L(_ zh: String, _ en: String) -> String { AppLanguage.isEnglish ? en : zh }
