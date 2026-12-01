using System.Globalization;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace GearGenerator.Assembly;

/// <summary>
/// An assembly job's result made to fit what SW-Agent carries (PLAN-MCP §2.4), never cut silently:
/// <list type="bullet">
/// <item><see cref="Success"/>: what a clean job hands to <c>ctx.SetResult</c>. SW-Agent's QueryResultWalker refuses
/// a value past 4,000,000 of its own characters (SDK 690c698), and that refusal fails a change that was made cleanly.
/// The call log goes first, said to be gone; a result still too large is a failure naming its size
/// (<see cref="ResultTooLargeException"/>). The prices are the part worker's (<c>GearEntry.WalkerCharacters</c>), which
/// GearGenerator.Worker.Tests holds to the walker itself.</item>
/// <item><see cref="Failure"/>: what a failed job carries in SW-Agent's job-failure exception, which SW-Agent keeps
/// inline up to <c>ResultJson.CapCharacters - 4000</c> bytes and otherwise replaces with <c>{truncated: true}</c>.
/// The failures, where it stopped, what was created (what cleanup removes) and the turn test's report are kept longest;
/// whatever is left out is named in <c>notCarried</c> with its size, so Python never reads a missing list as an empty
/// reading.</item>
/// </list>
/// </summary>
public static class ResultFit
{
    /// <summary>A failed result's most bytes (SW-Agent: about 16,000; a margin is left).</summary>
    public const int FailureResultBytes = 15_000;

    /// <summary>A clean result's most characters as SW-Agent's walker prices them (its limit is 4,000,000).</summary>
    public const long SuccessResultCharacters = 3_900_000;

    /// <summary>QueryResultLimits.MaxDepth: the walker refuses a list or object nested this deep.</summary>
    public const int WalkerMaxDepth = 32;

    /// <summary>The longest requestKey there is (<c>model.check_request_key</c>).</summary>
    public const int RequestKeyCharacters = 128;

    private static readonly int[] ClipTo = [4_000, 2_000, 1_000, 500, 250, 128, 64];

    // The lists and objects a failed result leaves out, in this order, when it must; each is named in notCarried.
    private static readonly string[] Droppable = ["dimensions", "features", "mates", "read"];

    /// <summary>
    /// The value for <c>ctx.SetResult</c>, as plain data: the whole result when the walker prices it at most
    /// <see cref="SuccessResultCharacters"/>; else the result with <c>callLog</c> reduced to its count, saying so, and
    /// <paramref name="cutNote"/> a progress line saying the same.
    /// </summary>
    /// <exception cref="ResultTooLargeException">The result is too large even without its call log; it carries the
    /// result as a fitted failure.</exception>
    public static object? Success(JsonObject result, out string? cutNote)
    {
        ArgumentNullException.ThrowIfNull(result);
        cutNote = null;
        var whole = Plain(JsonSerializer.SerializeToElement(result));
        var priced = WalkerCharacters(whole);
        if (priced <= SuccessResultCharacters)
            return whole;
        var why = string.Create(CultureInfo.InvariantCulture,
            $"The whole result was {Priced(priced)}, over the {SuccessResultCharacters:N0} this worker sends so that SW-Agent's walker (4,000,000) does not refuse a clean change; the call log's entries are not carried.");
        var cut = (JsonObject)result.DeepClone();
        cut["callLog"] = LogCount(result["callLog"], why);
        var value = Plain(JsonSerializer.SerializeToElement(cut));
        var left = WalkerCharacters(value);
        if (left <= SuccessResultCharacters)
        {
            cutNote = string.Create(CultureInfo.InvariantCulture,
                $"CALL LOG NOT CARRIED: the result was {Priced(priced)}; the call log's entries were left out and say so.");
            return value;
        }
        var sentence = string.Create(CultureInfo.InvariantCulture,
            $"The job ran cleanly, but its result is {Priced(left)} even with the call log's entries left out, over the {SuccessResultCharacters:N0} this worker sends (SW-Agent's walker refuses past 4,000,000); it is reported as a failure so that the result is not lost unsaid.");
        cut["ok"] = false;
        if (cut["failures"] is not JsonArray failures)
            cut["failures"] = failures = [];
        failures.Add(new JsonArray("the result", sentence));
        cut["stoppedAt"] = "the result";
        throw new ResultTooLargeException(sentence, Failure(cut));
    }

    /// <summary>A failed result cut to at most <paramref name="limitBytes"/> as SW-Agent writes it; see the class.</summary>
    public static JsonObject Failure(JsonObject result, int limitBytes = FailureResultBytes)
    {
        ArgumentNullException.ThrowIfNull(result);
        var json = (JsonObject)result.DeepClone();
        if (json["requestKey"] is JsonValue keyNode && keyNode.TryGetValue<string>(out var key) && key.Length > RequestKeyCharacters)
        {
            json["requestKey"] = "";
            json["requestKeyNotCarried"] = string.Create(CultureInfo.InvariantCulture,
                $"The job's requestKey is {key.Length:N0} characters, longer than any requestKey (1 to {RequestKeyCharacters}), so it is not carried.");
        }
        // A failed result always carries its call log as a count and its failed calls.
        if (json["callLog"] is JsonObject log && log["entries"] is JsonArray)
            json["callLog"] = FailedLog(log);
        if (Fits(json, limitBytes))
            return json;

        if (json["done"] is JsonArray done)
        {
            json["done"] = new JsonObject
            {
                ["count"] = done.Count,
                ["last"] = new JsonArray([.. done.Skip(Math.Max(0, done.Count - 5)).Select(n => n?.DeepClone())]),
            };
        }
        if (Fits(json, limitBytes))
            return json;
        if (json["callLog"] is JsonObject failedLog && failedLog["lastCalls"] is not null)
        {
            failedLog.Remove("lastCalls");
            if (Fits(json, limitBytes))
                return json;
        }

        var notCarried = json["notCarried"] as JsonObject ?? [];
        json["notCarried"] = notCarried;
        foreach (var name in Droppable)
        {
            if (Fits(json, limitBytes))
                return json;
            if (json[name] is not { } node || node is JsonArray { Count: 0 } || node is JsonObject { Count: 0 })
                continue;
            notCarried[name] = node switch
            {
                JsonArray list => list.Count,
                JsonObject map => new JsonArray([.. map.Select(p => (JsonNode)JsonValue.Create(p.Key))]),
                _ => 1,
            };
            json.Remove(name);
        }
        if (json["turnTest"] is JsonObject test && test["putBack"] is JsonArray trace && !Fits(json, limitBytes))
        {
            notCarried["turnTest.putBack"] = trace.Count;
            test.Remove("putBack");
        }
        if (Fits(json, limitBytes))
            return json;

        foreach (var most in ClipTo)
        {
            var clipped = Clipped(json, most);
            clipped["textsCut"] = most;
            if (Fits(clipped, limitBytes))
                return clipped;
        }
        return Receipt(json, limitBytes);
    }

    /// <summary>The last resort: what failed, where, and what was created, each text and list held short.</summary>
    private static JsonObject Receipt(JsonObject json, int limitBytes)
    {
        var failures = json["failures"] as JsonArray ?? [];
        var created = json["created"] as JsonObject;
        JsonObject Make(int names, int text)
        {
            JsonArray Short(JsonNode? list) => list is JsonArray items
                ? new JsonArray([.. items.Take(names).Select(n => (JsonNode)JsonValue.Create(Clip(Text(n), text)))])
                : [];
            var receipt = new JsonObject
            {
                ["schema"] = json["schema"]?.DeepClone(),
                ["job"] = json["job"]?.DeepClone(),
                ["requestKey"] = json["requestKey"]?.DeepClone(),
                ["ok"] = false,
                ["library"] = json["library"]?.DeepClone(),
                ["failuresCount"] = failures.Count,
                ["failures"] = new JsonArray([.. failures.Take(3).Select(f => (JsonNode)new JsonArray(
                    Clip(f is JsonArray { Count: >= 1 } p ? Text(p[0]) : "", text), Clip(f is JsonArray { Count: >= 2 } q ? Text(q[1]) : "", text * 2)))]),
                ["stoppedAt"] = Clip(Text(json["stoppedAt"]), text),
                // created holds only what jobs.result.parse reads there; its full counts stand beside it.
                ["created"] = new JsonObject
                {
                    ["documents"] = Short(created?["documents"]),
                    ["components"] = Short(created?["components"]),
                    ["mates"] = Short(created?["mates"]),
                },
                ["createdCounts"] = new JsonObject
                {
                    ["documents"] = (created?["documents"] as JsonArray)?.Count ?? 0,
                    ["components"] = (created?["components"] as JsonArray)?.Count ?? 0,
                    ["mates"] = (created?["mates"] as JsonArray)?.Count ?? 0,
                },
                ["left"] = json["left"]?.DeepClone(),
                ["notCarried"] = new JsonObject
                {
                    ["receipt"] = "everything but the failures, where it stopped and what was created: the result was too large for SW-Agent's inline failure limit",
                },
            };
            return receipt;
        }
        foreach (var (names, text) in new[] { (50, 200), (20, 100), (10, 64) })
        {
            var receipt = Make(names, text);
            if (Fits(receipt, limitBytes))
                return receipt;
        }
        // Not reached for any limit above 4,000 bytes: three failures of at most 64 and 128 characters, three lists of
        // ten names of at most 64, and a requestKey of at most 128, even escaped six bytes a character.
        return Make(5, 32);
    }

    private static JsonObject FailedLog(JsonObject log)
    {
        var entries = (JsonArray)log["entries"]!;
        var failed = entries.Where(e => e is JsonObject o && o["error"] is JsonObject).TakeLast(3).Select(e => e?.DeepClone());
        return new JsonObject
        {
            ["format"] = log["format"]?.DeepClone() ?? 1,
            ["entriesCount"] = entries.Count,
            ["failedCalls"] = new JsonArray([.. failed]),
            ["lastCalls"] = new JsonArray([.. entries.Skip(Math.Max(0, entries.Count - 10)).Select(e => e?.DeepClone())]),
            ["cut"] = "A failed job's result is cut to fit SW-Agent's inline limit; the call log is carried as its count, its last failed calls and its last calls.",
        };
    }

    private static JsonObject LogCount(JsonNode? log, string why) => new()
    {
        ["format"] = 1,
        ["complete"] = false,
        ["entriesCount"] = log is JsonObject o && o["entries"] is JsonArray a ? a.Count : log is JsonArray list ? list.Count : 0,
        ["entries"] = new JsonArray(),
        ["cut"] = why,
    };

    /// <summary>A copy with every text shortened to <paramref name="most"/> (<see cref="Clip"/>), the top-level
    /// requestKey kept whole (Python compares it).</summary>
    private static JsonObject Clipped(JsonObject node, int most)
    {
        JsonNode? Copy(JsonNode? n) => n switch
        {
            JsonObject o => new JsonObject(o.Select(p => KeyValuePair.Create(p.Key, Copy(p.Value)))),
            JsonArray a => new JsonArray([.. a.Select(Copy)]),
            JsonValue v when v.TryGetValue<string>(out var text) => JsonValue.Create(Clip(text, most)),
            _ => n?.DeepClone(),
        };
        var copy = (JsonObject)Copy(node)!;
        if (node["requestKey"] is { } key)
            copy["requestKey"] = key.DeepClone();
        return copy;
    }

    /// <summary><paramref name="text"/> as it is within <paramref name="most"/> characters; else its start and end
    /// around a note of how long it was. A surrogate pair is never split.</summary>
    public static string Clip(string text, int most)
    {
        ArgumentNullException.ThrowIfNull(text);
        if (text.Length <= most)
            return text;
        var note = string.Create(CultureInfo.InvariantCulture, $" [... {text.Length} characters, the middle cut ...] ");
        var keep = Math.Max(0, most - note.Length);
        var head = keep / 2;
        if (head > 0 && char.IsHighSurrogate(text[head - 1]))
            head--;
        var tail = text.Length - (keep - head);
        if (tail < text.Length && char.IsLowSurrogate(text[tail]))
            tail++;
        return string.Concat(text.AsSpan(0, head), note, text.AsSpan(tail));
    }

    private static string Text(JsonNode? node) => node is JsonValue v && v.TryGetValue<string>(out var s) ? s : "";

    /// <summary>The bytes SW-Agent writes for the result (its Utf8JsonWriter, the default encoder).</summary>
    public static int Bytes(JsonObject json) => JsonSerializer.SerializeToUtf8Bytes(json).Length;

    private static bool Fits(JsonObject json, int limitBytes) => Bytes(json) <= limitBytes;

    private static string Priced(long? characters) => characters is { } n
        ? string.Create(CultureInfo.InvariantCulture, $"{n:N0} characters as SW-Agent's walker counts them")
        : $"a value SW-Agent's walker refuses at any size (nested {WalkerMaxDepth} deep, or a number JSON cannot hold)";

    /// <summary>JSON as plain data (dictionaries, lists, text, whole numbers, doubles, flags, null): what
    /// <c>ctx.SetResult</c> takes; it refuses a JSON DOM value. A number with no fraction or exponent that fits a long
    /// stays whole.</summary>
    public static object? Plain(JsonElement e) => e.ValueKind switch
    {
        JsonValueKind.Object => e.EnumerateObject().ToDictionary(p => p.Name, p => Plain(p.Value), StringComparer.Ordinal),
        JsonValueKind.Array => e.EnumerateArray().Select(Plain).ToList(),
        JsonValueKind.String => e.GetString(),
        JsonValueKind.Number => e.GetRawText().AsSpan().IndexOfAny(".eE") < 0 && e.TryGetInt64(out var whole) ? (object)whole : e.GetDouble(),
        JsonValueKind.True => true,
        JsonValueKind.False => false,
        _ => null,
    };

    /// <summary>What SW-Agent's QueryResultWalker charges for a value <see cref="Plain"/> made, or null when it refuses
    /// it at any size: null 4, a flag 5, a whole number 20, a finite double 24, a text its length plus 2, each list item
    /// 1 more, each object entry its name's length plus 4 more; nesting <see cref="WalkerMaxDepth"/> deep is refused.</summary>
    public static long? WalkerCharacters(object? value)
    {
        long total = 0;
        return Price(value, 0, ref total) ? total : null;
    }

    private static bool Price(object? value, int depth, ref long total)
    {
        switch (value)
        {
            case null:
                total += 4;
                return true;
            case bool:
                total += 5;
                return true;
            case string text:
                total += text.Length + 2L;
                return true;
            case long or int:
                total += 20;
                return true;
            case double d:
                total += 24;
                return double.IsFinite(d);
            case Dictionary<string, object?> map:
                if (depth >= WalkerMaxDepth)
                    return false;
                foreach (var (name, item) in map)
                {
                    total += 1 + name.Length + 3L;
                    if (!Price(item, depth + 1, ref total))
                        return false;
                }
                return true;
            case List<object?> list:
                if (depth >= WalkerMaxDepth)
                    return false;
                foreach (var item in list)
                {
                    total += 1;
                    if (!Price(item, depth + 1, ref total))
                        return false;
                }
                return true;
            default:
                return false;
        }
    }
}

/// <summary>A clean job's result too large for SW-Agent to take even without its call log: the change must fail
/// with <see cref="Result"/> (already fitted as a failure) and this message.</summary>
public sealed class ResultTooLargeException : Exception
{
    public ResultTooLargeException()
    {
        Result = [];
    }

    public ResultTooLargeException(string message) : base(message)
    {
        Result = [];
    }

    public ResultTooLargeException(string message, Exception innerException) : base(message, innerException)
    {
        Result = [];
    }

    public ResultTooLargeException(string message, JsonObject result) : base(message)
    {
        Result = result;
    }

    public JsonObject Result { get; }
}
