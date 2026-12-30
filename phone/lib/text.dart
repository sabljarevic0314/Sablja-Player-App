/// Words: searching without accents or in Cyrillic, languages, and subtitles in old encodings.
library;

import 'dart:convert';

const _cyrillic = {
  'а': 'a', 'б': 'b', 'в': 'v', 'г': 'g', 'д': 'd', 'ђ': 'dj', 'е': 'e', 'ж': 'z', 'з': 'z', 'и': 'i', 'ј': 'j', 'к': 'k', 'л': 'l', 'љ': 'lj',
  'м': 'm', 'н': 'n', 'њ': 'nj', 'о': 'o', 'п': 'p', 'р': 'r', 'с': 's', 'т': 't', 'ћ': 'c', 'у': 'u', 'ф': 'f', 'х': 'h', 'ц': 'c', 'ч': 'c',
  'џ': 'dz', 'ш': 's', 'й': 'j', 'ы': 'y', 'э': 'e', 'ю': 'ju', 'я': 'ja', 'щ': 'sc', 'ь': '', 'ъ': '', 'ё': 'e',
};
const _plain = {
  'đ': 'dj', 'ž': 'z', 'č': 'c', 'ć': 'c', 'š': 's', 'á': 'a', 'à': 'a', 'â': 'a', 'ä': 'a', 'ã': 'a', 'å': 'a', 'ą': 'a', 'é': 'e', 'è': 'e',
  'ê': 'e', 'ë': 'e', 'ę': 'e', 'ě': 'e', 'í': 'i', 'ì': 'i', 'î': 'i', 'ï': 'i', 'ó': 'o', 'ò': 'o', 'ô': 'o', 'ö': 'o', 'õ': 'o', 'ø': 'o',
  'ő': 'o', 'ú': 'u', 'ù': 'u', 'û': 'u', 'ü': 'u', 'ű': 'u', 'ů': 'u', 'ý': 'y', 'ñ': 'n', 'ń': 'n', 'ň': 'n', 'ł': 'l', 'ś': 's', 'ş': 's',
  'ß': 'ss', 'ź': 'z', 'ż': 'z', 'ř': 'r', 'ť': 't', 'ç': 'c', 'æ': 'ae', 'œ': 'oe', 'ğ': 'g', 'ı': 'i',
};

String fold(String text) {
  final out = StringBuffer();
  for (final c in text.toLowerCase().split('')) {
    out.write(_cyrillic[c] ?? _plain[c] ?? c);
  }
  return out.toString();
}

/// Do all the words appear?
bool matches(String text, String wanted) {
  final t = fold(text);
  return fold(wanted).split(RegExp(r'\s+')).every(t.contains);
}

String clock(Duration d) {
  final s = (d.inSeconds % 60).toString().padLeft(2, '0');
  final m = d.inMinutes % 60;
  return d.inHours > 0 ? '${d.inHours}:${m.toString().padLeft(2, '0')}:$s' : '$m:$s';
}

String plural(int n, String word) => '$n $word${n == 1 ? '' : 's'}';

/// The codes for each language; the first ones are what the player is asked for.
const languages = {
  'English': ['eng', 'en'], 'Serbian': ['srp', 'sr', 'scc'], 'Croatian': ['hrv', 'hr', 'scr'], 'Bosnian': ['bos', 'bs'],
  'Slovenian': ['slv', 'sl'], 'Macedonian': ['mkd', 'mk', 'mac'], 'German': ['ger', 'de', 'deu'], 'French': ['fre', 'fr', 'fra'],
  'Italian': ['ita', 'it'], 'Spanish': ['spa', 'es'], 'Portuguese': ['por', 'pt', 'pob'], 'Russian': ['rus', 'ru'], 'Polish': ['pol', 'pl'],
  'Turkish': ['tur', 'tr'], 'Hungarian': ['hun', 'hu'], 'Greek': ['gre', 'el', 'ell'], 'Romanian': ['rum', 'ro', 'ron'],
  'Bulgarian': ['bul', 'bg'], 'Czech': ['cze', 'cs', 'ces'], 'Dutch': ['dut', 'nl', 'nld'], 'Swedish': ['swe', 'sv'],
  'Arabic': ['ara', 'ar'], 'Hindi': ['hin', 'hi'], 'Japanese': ['jpn', 'ja'], 'Korean': ['kor', 'ko'], 'Chinese': ['chi', 'zh', 'zho'],
};

/// "sr-Latn" and "srp" are both Serbian.
String language(String? code) {
  final c = (code ?? '').toLowerCase().split(RegExp('[-_]')).first;
  for (final e in languages.entries) {
    if (e.value.contains(c) || e.key.toLowerCase() == c) return e.key;
  }
  return code ?? '';
}

const _cp1250 = '€\u0081‚\u0083„…†‡\u0088‰Š‹ŚŤŽŹ\u0090‘’“”•–—\u0098™š›śťžź\u00a0ˇ˘Ł¤Ą¦§¨©Ş«¬\u00ad®Ż°±˛ł´µ¶·¸ąş»Ľ˝ľż'
    'ŔÁÂĂÄĹĆÇČÉĘËĚÍÎĎĐŃŇÓÔŐÖ×ŘŮÚŰÜÝŢßŕáâăäĺćçčéęëěíîďđńňóôőö÷řůúűüýţ˙';

/// Subtitles as text: UTF-8 or UTF-16, else the Windows encoding of Central Europe, as on the desktop.
String subtitleText(List<int> bytes) {
  if (bytes.length > 1 && (bytes[0] == 0xff && bytes[1] == 0xfe || bytes[0] == 0xfe && bytes[1] == 0xff)) {
    final little = bytes[0] == 0xff;
    return String.fromCharCodes([
      for (var i = 2; i + 1 < bytes.length; i += 2) little ? bytes[i] | bytes[i + 1] << 8 : bytes[i] << 8 | bytes[i + 1],
    ]);
  }
  try {
    final text = utf8.decode(bytes);
    return text.startsWith('\ufeff') ? text.substring(1) : text;
  } on FormatException {
    return String.fromCharCodes([for (final b in bytes) b < 128 ? b : _cp1250.codeUnitAt(b - 128)]);
  }
}
