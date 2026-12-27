// Local distance estimates for a bounded set of excerpts. No generative model.
import Foundation
import NaturalLanguage

struct Request: Decodable {
    let question: String
    let evidence: [String]
}
let input = try JSONDecoder().decode(Request.self, from: FileHandle.standardInput.readDataToEndOfFile())
let embedding = NLEmbedding.sentenceEmbedding(for: .simplifiedChinese)
let scores = input.evidence.compactMap { embedding?.distance(between: input.question, and: $0) }
FileHandle.standardOutput.write(try JSONEncoder().encode(scores))
