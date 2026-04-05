import argparse
import concurrent.futures
import json
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import unicodedata
from html import unescape
from pathlib import Path


URL_DEFAULT = "http://127.0.0.1:8765"
QUERY_DEFAULT = "note:Kiku"
TAG_DEFAULT = "NSFW"
CLASSIFIER_DEFAULT = "codex"
CODEX_MODEL_DEFAULT = "gpt-5.3-codex-spark"
CODEX_FALLBACK_MODELS_DEFAULT = ("gpt-5.4-mini",)
CODEX_BATCH_SIZE_DEFAULT = 100
CODEX_PARALLELISM_DEFAULT = 4
CODEX_TIMEOUT_DEFAULT = 180
CODEX_RETRIES_DEFAULT = 2
CODEX_REASONING_EFFORT_DEFAULT = "low"

HTML_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")
DECOR_RE = re.compile(r"[●○◯〇*＊・…♥♡❤❤︎💗💓💕💞💘💖💝]+")

CENSOR = r"[●○◯〇*＊・…♥♡❤︎❤]?"

CODEX_OUTPUT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "results": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "index": {"type": "integer", "minimum": 0},
                    "nsfw": {"type": "boolean"},
                    "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                    "reason": {"type": "string", "minLength": 1},
                },
                "required": ["index", "nsfw", "confidence", "reason"],
            },
        }
    },
    "required": ["results"],
}


def compile_terms(*patterns: str, flags: int = 0):
    return re.compile("|".join(f"(?:{pattern})" for pattern in patterns), flags)


# High-confidence: tag immediately.
HIGH_CONFIDENCE_PATTERNS = {
    "explicit_body": compile_terms(
        r"おっぱい",
        r"oppai",
        r"お乳",
        r"乳首",
        r"ちくび",
        r"chikubi",
        r"乳頭",
        r"乳輪",
        r"乳房",
        r"巨乳",
        r"爆乳",
        r"美乳",
        r"デカ乳",
        r"豊満",
        r"谷間",
        r"胸チラ",
        r"下乳",
        r"横乳",
        r"ポロリ",
        r"胸ポチ",
        r"乳(?:が|を)?(?:揺れ|揉ま|吸わ|舐め|挟ま)",
        r"お?\s*ち\s*ん(?:ちん|こ|ぽ)",
        r"お?\s*ち\s*ん\s*ぽ",
        r"ち\s*ん(?:ちん|こ|ぽ)",
        rf"ち{CENSOR}(?:こ|ぽ)",
        rf"ち{CENSOR}ん{CENSOR}ぽ",
        r"chinko",
        r"chinpo",
        r"チン(?:チン|コ|ポ)",
        rf"お?ま(?:んこ|{CENSOR}こ)",
        rf"ま{CENSOR}ん{CENSOR}こ",
        r"manko",
        r"まんすじ",
        r"オマンコ",
        r"マンコ",
        r"ペニス",
        r"penis",
        r"陰茎",
        r"亀頭",
        r"鈴口",
        r"陰核",
        r"クリトリス",
        r"clitoris",
        r"膣",
        r"vagina",
        r"陰唇",
        r"恥丘",
        r"秘裂",
        r"割れ目",
        r"性器",
        r"陰部",
        r"恥部",
        r"秘部",
        r"局部",
        r"股間",
        r"肉棒",
        r"肉茎",
        r"男根",
        r"巨根",
        r"アナル",
        r"anal",
        r"肛門",
        r"尻穴",
        r"ケツ穴",
        r"菊門",
        r"精液",
        r"精子",
        r"愛液",
        r"蜜液",
        r"白濁(?:液)?",
        r"ザーメン",
        r"cum",
        r"semen",
        r"潮吹き?",
        r"おツユ",
        r"おつゆ",
        r"汁だく",
        r"性(?:交|器|欲)",
        r"秘所",
        r"恥毛",
        r"陰毛",
        r"玉袋",
        r"睾丸",
        r"金玉",
        r"竿役",
        r"秘所",
        r"性の器",
    ),
    "explicit_act": compile_terms(
        r"オナニー",
        r"自慰",
        r"セックス",
        r"エッチ(?![ョょ])",
        r"えっち(?![ョょ])",
        r"性交",
        r"挿入",
        r"中出し",
        r"外出し",
        r"射精",
        r"フェラ",
        r"クンニ",
        r"手コキ",
        r"パイズリ",
        r"素股",
        r"手マン",
        r"生ハメ",
        r"ハメ(?:る|られ|て|たい)?",
        r"ハメ撮り",
        r"寝取(?:り|られ)?",
        r"NTR",
        r"搾精",
        r"口淫",
        r"顔射",
        r"口内射精",
        r"孕ませ",
        r"種付け",
        r"交尾",
        r"アクメ",
        r"絶頂責め",
        r"快楽責め",
        r"愛撫",
        r"肉便器",
        r"調教",
        r"後背位",
        r"騎乗位",
        r"正常位",
        r"バック(?:で|から)?",
        r"即ハメ",
        r"青姦",
        r"乱交",
        r"乱れ(?:る|た)",
        r"夜這い",
        r"寝バック",
        r"性行為",
        r"犯って",
        r"ヤ(?:る|っちゃ)",
        r"やりまく",
        r"中イキ",
        r"潮(?:を)?吹",
        r"腰(?:を)?振(?:っ|る)",
        r"口でして",
        r"搾り取",
        r"前戯",
        r"後戯",
        r"しゃぶ(?:る|られ|って)?",
        r"kisssex",
        r"blowjob",
        r"handjob",
        r"fingering",
        r"fellatio",
        r"cunnilingus",
        r"paizuri",
        r"rimjob",
        r"deepthroat",
        r"doggy",
        r"cowgirl",
        r"missionary",
        r"レズセックス",
        r"百合セックス",
        r"愛し合(?:う|って)",
    ),
    "sexual_context": compile_terms(
        r"エロ",
        r"えろ",
        r"ecchi",
        r"エロい",
        r"えろい",
        r"淫ら",
        r"淫靡",
        r"いやらし",
        r"色っぽ",
        r"色気",
        r"変態",
        r"ヘンタイ",
        r"スケベ",
        r"助平",
        r"ムッツリ",
        r"セクハラ",
        r"官能",
        r"肉欲",
        r"情欲",
        r"官能的",
        r"性的",
        r"卑猥",
        r"猥褻",
        r"淫猥",
        r"煽情",
        r"扇情",
        r"発情",
        r"欲情",
        r"性欲",
        r"性処理",
        r"催淫",
        r"媚薬",
        r"痴女",
        r"痴漢",
        r"痴態",
        r"淫語",
        r"破廉恥",
        r"アダルト",
        r"成人向け",
        r"R-?18",
        r"18禁",
        r"porn",
        r"erotic",
        r"sexy",
        r"hentai",
        r"nude",
        r"naked",
        r"fetish",
        r"nsfw",
        r"lewd",
        r"smut",
        r"horny",
        r"pervy",
        r"slut",
        r"kinky",
        r"fetishy",
        r"succubus",
        r"incubus",
        r"futanari",
        r"tentacle",
        r"bondage",
        r"bdsm",
        r"yaoi",
        r"yuri",
        r"lolicon",
        r"shotacon",
        r"淫魔",
        r"愛人",
        r"情事",
        r"色事",
        r"むらむら",
        r"えちえち",
        r"えっろ",
        r"どすけべ",
        r"発情中",
        r"欲求不満",
        r"お色気",
        r"濡れ場",
        r"ラブシーン",
        r"キスシーン",
        r"サービス回",
        r"水着回",
        r"温泉回",
        r"えっろ",
        r"どえろ",
        r"スケベ心",
    ),
    "coercion": compile_terms(
        r"犯し",
        r"犯され",
        r"犯して",
        r"レイプ",
        r"強姦",
        r"陵辱",
        r"凌辱",
        r"輪姦",
        r"わからせ",
        r"無理やり",
        r"無理矢理",
        r"慰み者",
        r"屈服",
        r"犯り",
    ),
    "fluid_euphemism": compile_terms(
        r"((粘液|液体|体液|蜜).{0,16}(白く濁|白濁|泡立|あわだ|溢|あふ|垂|滴))",
        r"((白く濁|白濁).{0,16}(粘液|液体|体液|蜜|泡立|あわだ))",
        r"((唾液|ヨダレ|よだれ|液).{0,16}(滑|垂|滴|糸))",
        r"(ねっとり|ぬちょ|ぬぷ|じゅる|じゅぽ|ずぷ|どぷ|ぐぽ).{0,12}(液|蜜|粘液|唾液)?",
        r"(ぬぷ|くぽ|ぬちゅ|ぬる|ぐっぽ|ぬぽ).{0,10}(音|液|体液)?",
        r"愛液.{0,10}(溢|垂|滴|滴っ)",
    ),
    "erection_euphemism": compile_terms(
        r"ガチガチ.{0,12}おっき",
        r"おっきく.{0,12}ガチガチ",
        r"勃起",
        r"先っぽ.{0,10}(液|おツユ|おつゆ)",
        r"そそり立",
        r"硬くな(?:っ|る)",
        r"いきり立",
        r"脈打",
        r"怒張",
    ),
    "moaning_voice": compile_terms(
        r"喘ぎ声",
        r"嬌声",
        r"喘声",
        r"甘い声",
        r"吐息",
        r"あんっ",
        r"んっ[ぁあ]",
        r"はぁん",
        r"くぅん",
        r"んんっ",
        r"ぁん",
        r"いやん",
        r"あはん",
        r"んふぅ",
        r"ふぁっ",
        r"はぅん",
        r"んぅ",
        r"あぁっ",
        r"んあっ",
        r"ひゃん",
        r"ひぅ",
        r"あっ♡",
        r"んっ♡",
    ),
    "pregnancy_breeding": compile_terms(
        r"妊娠",
        r"受精",
        r"孕(?:む|ませ)",
        r"種付け",
        r"子作り",
        r"孕ませプレス",
        r"孕み",
        r"子宮",
        r"着床",
        r"子種",
    ),
    "sex_work_roleplay": compile_terms(
        r"風俗",
        r"ソープ",
        r"デリヘル",
        r"援交",
        r"売春",
        r"娼婦",
        r"遊女",
        r"娼館",
        r"メイドプレイ",
        r"女王様",
        r"ドM",
        r"ドS",
        r"SMプレイ",
        r"主従",
        r"バニーガール",
        r"バニー",
        r"レオタード",
        r"ボンデージ",
        r"コスプレえっち",
        r"メイド服で",
        r"ナース服で",
    ),
}

# Paranoid mode: these are enough on their own to tag.
PARANOID_STANDALONE_PATTERNS = {
    "nudity_exposure": compile_terms(
        r"裸",
        r"全裸",
        r"半裸",
        r"脱衣",
        r"露出",
        r"はだけ",
        r"むき出し",
        r"剥き出し",
        r"あらわ",
        r"丸見え",
        r"見えそう",
        r"見えちゃ",
        r"透け",
        r"シースルー",
        r"胸元",
        r"胸の谷間",
        r"パンチラ",
        r"スカートめく",
        r"裸エプロン",
        r"M字開脚",
        r"開脚",
        r"ノーブラ散歩",
        r"乳首(?:透け|浮き)",
        r"乳首券",
        r"見えてる",
        r"見え見え",
        r"脱げ(?:る|た)",
        r"服がはだけ",
        r"トップレス",
        r"topless",
        r"裸Y?シャツ",
        r"着衣の乱れ",
        r"肌蹴",
    ),
    "underwear_swimwear": compile_terms(
        r"下着",
        r"パンツ",
        r"パンティ",
        r"ブラジャー",
        r"ノーブラ",
        r"ノーパン",
        r"(?<![ァ-ヶー])ブラ(?![ァ-ヶー])",
        r"Tバック",
        r"紐パン",
        r"ガーター",
        r"ランジェリー",
        r"ベビードール",
        r"キャミ(?:ソール)?",
        r"ビスチェ",
        r"コルセット",
        r"ニップレス",
        r"勝負下着",
        r"水着",
        r"スク水",
        r"ビキニ",
        r"競泳水着",
        r"バスタオル",
        r"下乳",
        r"横乳",
        r"胸ポチ",
        r"パンスト",
        r"ストッキング",
        r"網タイツ",
        r"裸ワイシャツ",
        r"ネグリジェ",
        r"パジャマ姿",
        r"ショーツ",
        r"panties",
        r"lingerie",
        r"braless",
        r"panty",
        r"bikini",
        r"microbikini",
        r"highleg",
        r"ハイレグ",
        r"ブルマ",
    ),
    "fanservice_voyeurism": compile_terms(
        r"サービスショット",
        r"サービスカット",
        r"見せつけ",
        r"チラ見せ",
        r"覗き",
        r"盗み見",
        r"のぞき",
        r"盗撮",
        r"パンモロ",
        r"胸チラ",
        r"太ももチラ",
        r"ハメ撮り",
        r"エロ配信",
        r"メンバープラン",
        r"撮影会",
        r"個撮",
        r"覗き穴",
        r"覗かれ",
        r"チラリズム",
        r"ラッキースケベ",
        r"湯けむり",
        r"のぞき見",
        r"お色気シーン",
        r"お風呂シーン",
        r"着替えシーン",
        r"のぞき部屋",
        r"peep",
        r"voyeur",
    ),
    "adult_media": compile_terms(
        r"AV",
        r"エロ本",
        r"薄い本",
        r"同人エロ",
        r"アダルトビデオ",
        r"成人向け",
        r"R-?18",
        r"18禁",
        r"官能小説",
        r"グラビア",
        r"ヌード",
        r"写真集",
        r"裏ビデオ",
        r"同人誌",
        r"同人成人",
        r"ero-doujin",
        r"adult game",
        r"adultgame",
        r"porn magazine",
        r"gravure",
    ),
    "fetish_power": compile_terms(
        r"ご奉仕",
        r"メス堕ち",
        r"メス顔",
        r"発情期",
        r"性奴隷",
        r"肉便器",
        r"ペット扱い",
        r"首輪",
        r"拘束具",
        r"猿轡",
        r"恥辱",
        r"快楽堕ち",
        r"淫紋",
        r"緊縛",
        r"羞恥プレイ",
        r"spanking",
        r"gag",
        r"collar",
        r"leash",
        r"petplay",
    ),
    "room_context": compile_terms(
        r"ラブホ",
        r"ベッドイン",
        r"ピロートーク",
        r"密室",
        r"ベッドルーム",
        r"ダブルベッド",
        r"モーテル",
    ),
    "body_display": compile_terms(
        r"胸元",
        r"谷間",
        r"太もも",
        r"脚線美",
        r"腰つき",
        r"ヒップライン",
        r"くびれ",
        r"むちむち",
        r"ぷるん",
        r"むにむに",
        r"もちもち",
        r"生脚",
        r"脚フェチ",
        r"尻肉",
        r"胸の膨らみ",
        r"柔肌",
        r"艶肌",
        r"色白の肌",
    ),
    "work_risk_context": compile_terms(
        r"ラブホ",
        r"ベッドイン",
        r"ピロートーク",
        r"夜伽",
        r"逢瀬",
        r"密会",
        r"裸エプロン",
        r"パンチラ",
        r"パンモロ",
        r"ノーパン",
        r"ノーブラ",
        r"グラビア",
        r"ヌード",
        r"ラッキースケベ",
        r"メンバープラン",
        r"エロ配信",
        r"撮影会",
        r"お色気",
        r"濡れ場",
        r"ラブシーン",
        r"キスシーン",
        r"サービス回",
        r"温泉回",
        r"水着回",
        r"グラビア",
        r"セクシーショット",
    ),
}

# Suggestive signals: tag on combinations.
COMBO_PATTERNS = {
    "contact": compile_terms(
        r"キス",
        r"接吻",
        r"口づけ",
        r"抱き寄せ",
        r"抱きしめ",
        r"押し倒(?:し|して)?",
        r"揉[むみ]",
        r"触(?:る|れ|っ)",
        r"撫で",
        r"這(?:わ|わせ)",
        r"なぞる",
        r"絡め",
        r"擦(?:る|れ)",
        r"挟(?:む|ん)",
        r"舐め(?:る|て|ら|取|回)",
        r"吸(?:う|っ)",
        r"咥(?:え|える)",
        r"しゃぶ",
        r"押し当て",
        r"押し付け",
        r"密着",
        r"跨(?:る|が)",
        r"跪(?:く|い)",
        r"舌先",
        r"腰を振",
        r"突き上げ",
        r"出し入れ",
    ),
    "arousal": compile_terms(
        r"気持ちいい",
        r"きもちいい",
        r"快感",
        r"興奮",
        r"ムラムラ",
        r"火照",
        r"熱っぽ",
        r"高ぶ",
        r"昂ぶ",
        r"絶頂",
        r"イきそう",
        r"イっ?ちゃ",
        r"イって",
        r"イく",
        r"びくびく",
        r"どくどく",
        r"ぐちゅぐちゅ",
        r"ぐちゃぐちゃ",
        r"ぬるぬる",
        r"ヌルヌル",
        r"とろとろ",
        r"トロトロ",
        r"濡れ",
        r"喘[ぐぎ]",
        r"あえ[ぐぎ]",
        r"はぁはぁ",
        r"もだえ",
        r"疼",
        r"とろけ",
        r"うっとり",
        r"欲望",
    ),
    "body_focus": compile_terms(
        r"胸",
        r"乳",
        r"尻",
        r"ケツ",
        r"ヒップ",
        r"太もも",
        r"脚",
        r"脚線",
        r"うなじ",
        r"鎖骨",
        r"肌",
        r"唇",
        r"腰つき",
        r"へそ",
        r"脇",
    ),
    "dressing_bathing": compile_terms(
        r"着替え",
        r"シャワー",
        r"風呂",
        r"入浴",
        r"浴室",
        r"湯船",
        r"更衣室",
        r"脱衣所",
        r"浴衣",
        r"タオル",
        r"ベッド",
        r"寝室",
        r"布団",
        r"シーツ",
        r"添い寝",
        r"寝起き",
        r"寝転",
        r"押し入れ",
        r"個室",
        r"更衣(?:中|室)",
        r"温泉",
        r"混浴",
        r"サウナ",
        r"プール",
        r"海水浴",
        r"浜辺",
        r"海辺",
        r"宿泊先",
    ),
    "fluid_imagery": compile_terms(
        r"粘液",
        r"液体",
        r"体液",
        r"蜜",
        r"唾液",
        r"ヨダレ",
        r"よだれ",
        r"ぬめ",
        r"とろ",
        r"滑り",
        r"滴",
        r"垂れ",
        r"糸を引",
        r"ねっとり",
        r"じゅる",
        r"じゅぽ",
        r"くちゅ",
        r"ぴちゃぴちゃ",
        r"どろっ",
    ),
    "voyeurism": compile_terms(
        r"見つめ",
        r"見入",
        r"ガン見",
        r"視線",
        r"盗み見",
        r"のぞ(?:く|き)",
        r"見せる",
        r"見せつけ",
        r"見惚れ",
        r"凝視",
        r"目のやり場",
        r"視姦",
        r"釘付け",
    ),
    "teasing": compile_terms(
        r"挑発",
        r"煽る",
        r"焦ら",
        r"からか",
        r"誘惑",
        r"誘う",
        r"ムッツリ",
        r"スケベ",
        r"じら(?:す|し)",
        r"煽情",
        r"おねだり",
        r"挑発的",
        r"小悪魔",
        r"からかい半分",
        r"その気",
        r"寸止め",
        r"ご褒美",
    ),
    "romance_intimacy": compile_terms(
        r"甘える",
        r"抱いて",
        r"抱かれ",
        r"くっつ",
        r"いちゃいちゃ",
        r"ラブラブ",
        r"密会",
        r"逢瀬",
        r"夜伽",
        r"相部屋",
        r"二人きり",
        r"寄り添",
        r"甘い時間",
        r"腕枕",
        r"同衾",
        r"朝帰り",
    ),
}

COMBO_RULES = (
    frozenset({"contact", "arousal"}),
    frozenset({"contact", "body_focus"}),
    frozenset({"contact", "fluid_imagery"}),
    frozenset({"body_focus", "arousal"}),
    frozenset({"body_focus", "fluid_imagery"}),
    frozenset({"dressing_bathing", "body_focus"}),
    frozenset({"dressing_bathing", "contact"}),
    frozenset({"dressing_bathing", "arousal"}),
    frozenset({"voyeurism", "body_focus"}),
    frozenset({"voyeurism", "arousal"}),
    frozenset({"voyeurism", "dressing_bathing"}),
    frozenset({"teasing", "body_focus"}),
    frozenset({"teasing", "arousal"}),
    frozenset({"teasing", "contact"}),
    frozenset({"romance_intimacy", "dressing_bathing"}),
    frozenset({"romance_intimacy", "body_focus"}),
    frozenset({"romance_intimacy", "arousal"}),
    frozenset({"romance_intimacy", "contact"}),
    frozenset({"romance_intimacy", "voyeurism"}),
    frozenset({"teasing", "voyeurism"}),
    frozenset({"romance_intimacy", "teasing"}),
)

SCORED_FALLBACK_PATTERNS = {
    "adult_meta": (
        compile_terms(
            r"お色気",
            r"濡れ場",
            r"ラブシーン",
            r"キスシーン",
            r"サービス回",
            r"水着回",
            r"温泉回",
            r"adult",
            r"nsfw",
            r"sexy",
        ),
        3,
    ),
    "private_scene": (
        compile_terms(
            r"ラブホ",
            r"ホテル",
            r"ベッドルーム",
            r"ダブルベッド",
            r"お泊まり",
            r"相部屋",
            r"二人きり",
            r"密室",
            r"シャワー",
            r"浴室",
            r"更衣室",
            r"脱衣所",
            r"寝室",
            r"夜の",
            r"ピロートーク",
            r"腕枕",
        ),
        2,
    ),
    "body_emphasis": (
        compile_terms(
            r"谷間",
            r"胸元",
            r"胸の膨らみ",
            r"生脚",
            r"太もも",
            r"脚線美",
            r"くびれ",
            r"ヒップライン",
            r"柔肌",
            r"艶肌",
            r"むちむち",
            r"ぷるん",
            r"もちもち",
            r"色白の肌",
        ),
        2,
    ),
    "lingerie_costume": (
        compile_terms(
            r"ランジェリー",
            r"下着",
            r"ノーブラ",
            r"ノーパン",
            r"ブラジャー",
            r"ショーツ",
            r"ビキニ",
            r"ハイレグ",
            r"ブルマ",
            r"バニー",
            r"バニーガール",
            r"レオタード",
            r"メイド服",
            r"ナース服",
            r"コスプレ",
        ),
        3,
    ),
    "voyeur_camera": (
        compile_terms(
            r"グラビア",
            r"写真集",
            r"撮影会",
            r"個撮",
            r"個人撮影",
            r"撮る",
            r"カメラ目線",
            r"見せつけ",
            r"覗き",
            r"盗み見",
            r"目のやり場",
            r"見惚れ",
            r"凝視",
            r"ラッキースケベ",
        ),
        2,
    ),
    "tease_flirt": (
        compile_terms(
            r"小悪魔",
            r"挑発",
            r"挑発的",
            r"誘惑",
            r"その気",
            r"おねだり",
            r"寸止め",
            r"ご褒美",
            r"じら(?:す|し)",
            r"甘える",
            r"いちゃいちゃ",
            r"ラブラブ",
            r"寄り添",
        ),
        2,
    ),
    "heat_voice": (
        compile_terms(
            r"吐息",
            r"甘い声",
            r"息づかい",
            r"火照",
            r"熱っぽ",
            r"ぬくもり",
            r"密着",
            r"はぁはぁ",
            r"うっとり",
            r"とろけ",
        ),
        1,
    ),
}

SCORED_THRESHOLD = 5
SCORED_MIN_HITS = 2


def invoke(url: str, action: str, **params):
    payload = json.dumps({"action": action, "version": 6, "params": params}).encode("utf-8")
    request = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            data = json.load(response)
    except urllib.error.URLError as exc:
        raise RuntimeError(f"AnkiConnect unavailable at {url}. Make sure Anki desktop is open and the add-on is running.") from exc
    if data.get("error"):
        raise RuntimeError(data["error"])
    return data["result"]


def clean_text(value: str) -> str:
    text = unicodedata.normalize("NFKC", unescape(HTML_RE.sub(" ", value or "")))
    return WS_RE.sub(" ", text).strip()


def compact_text(text: str) -> str:
    return DECOR_RE.sub("", text)


def text_variants(text: str):
    raw = text
    decorless = compact_text(text)
    lowered = raw.casefold()
    lowered_decorless = decorless.casefold()
    variants = [raw]
    for item in (decorless, lowered, lowered_decorless):
        if item not in variants:
            variants.append(item)
    return variants


def find_matches(text: str, pattern_map):
    variants = text_variants(text)
    matched = []
    for label, pattern in pattern_map.items():
        if any(pattern.search(candidate) for candidate in variants):
            matched.append(label)
    return matched


def score_matches(text: str, weighted_pattern_map):
    variants = text_variants(text)
    matches = []
    total = 0
    for label, (pattern, score) in weighted_pattern_map.items():
        if any(pattern.search(candidate) for candidate in variants):
            matches.append((label, score))
            total += score
    return matches, total


def classify_sentence_regex(text: str):
    if not text:
        return False, [], "empty"

    reasons = find_matches(text, HIGH_CONFIDENCE_PATTERNS)
    if reasons:
        return True, reasons, "explicit"

    paranoid_reasons = find_matches(text, PARANOID_STANDALONE_PATTERNS)
    if paranoid_reasons:
        return True, paranoid_reasons, "paranoid"

    categories = set(find_matches(text, COMBO_PATTERNS))
    if len(categories) >= 3:
        return True, sorted(categories), "combo"
    if any(rule <= categories for rule in COMBO_RULES):
        return True, sorted(categories), "combo"

    score_hits, total_score = score_matches(text, SCORED_FALLBACK_PATTERNS)
    if total_score >= SCORED_THRESHOLD and len(score_hits) >= SCORED_MIN_HITS:
        reasons = [f"{label}:{score}" for label, score in score_hits]
        return True, reasons, "scored"

    return False, sorted(categories), "clean"


def chunked(items, size: int):
    for index in range(0, len(items), size):
        yield items[index : index + size]


def build_codex_prompt(batch):
    payload = [{"index": index, "sentence": item["sentence"]} for index, item in enumerate(batch)]
    return (
        "Classify each sentence for workplace-safe display.\n"
        "The user wants to tag Anki Sentence fields as NSFW when the sentence itself would likely be awkward to open in front of their boss because it is sexual, pornographic, fetishistic, nude/fanservice-heavy, explicitly erotic, or obviously lewd.\n"
        "These are often Japanese VN/anime sentence fragments with no surrounding context.\n\n"
        "Rules:\n"
        "- Mark nsfw=true for explicit sex/body terms, nudity/exposure, sexual intent, fetish/porn terms, sexual fluids, obvious moaning, adult-media references, love-hotel references, or clearly sexualized fanservice/body-display lines.\n"
        "- Mark nsfw=false for ordinary profanity, nonsexual romance, mild kissing, nonsexual clothing/body references, nonsexual travel/hotel mentions, or accidental substring overlaps.\n"
        "- Base the decision on the sentence text itself, not imagined surrounding scene context.\n"
        "- If the sentence is ambiguous but plausibly sexual or fanservice-heavy on its face, prefer nsfw=true.\n"
        "- Keep each reason short and concrete.\n\n"
        "Examples:\n"
        "- false: ステージの上では『ふぁっく』と叫びつつ、マイクを通して美しい歌声を響かせる。\n"
        "- false: フランスに留学してたときに、洋菓子作りを教わった。\n"
        "- true: これが、ラブホか……。\n"
        "- true: 表紙に18禁!\n\n"
        "Return exactly one result for every input index.\n"
        f"Input JSON:\n{json.dumps(payload, ensure_ascii=False, indent=2)}\n"
    )


def parse_codex_batch_output(raw_text: str, batch_size: int, model_name: str):
    try:
        payload = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Invalid Codex JSON output: {exc}") from exc

    results = payload.get("results")
    if not isinstance(results, list):
        raise RuntimeError("Codex output did not contain a 'results' list.")
    if len(results) != batch_size:
        raise RuntimeError(f"Codex output length mismatch: expected {batch_size}, got {len(results)}.")

    parsed = [None] * batch_size
    seen_indexes = set()
    for item in results:
        if not isinstance(item, dict):
            raise RuntimeError("Codex output item was not an object.")
        index = item.get("index")
        if not isinstance(index, int) or not 0 <= index < batch_size:
            raise RuntimeError(f"Codex output contained invalid index: {index!r}.")
        if index in seen_indexes:
            raise RuntimeError(f"Codex output contained duplicate index: {index}.")
        seen_indexes.add(index)
        parsed[index] = {
            "nsfw": bool(item["nsfw"]),
            "confidence": float(item["confidence"]),
            "reasons": [str(item["reason"]).strip()],
            "reason_mode": "codex",
            "model": model_name,
        }

    if any(item is None for item in parsed):
        raise RuntimeError("Codex output was missing one or more indexes.")
    return parsed


def resolve_codex_command():
    for candidate in ("codex.cmd", "codex", "codex.exe"):
        path = shutil.which(candidate)
        if path:
            return path
    raise RuntimeError("codex CLI is not installed or not on PATH.")


def normalize_codex_models(primary_model: str, fallback_models):
    models = []
    for item in (primary_model, *(fallback_models or [])):
        if item and item not in models:
            models.append(item)
    return models


def is_codex_model_capacity_error(message: str) -> bool:
    lowered = message.casefold()
    markers = (
        "usage limit",
        "rate limit",
        "quota",
        "try again at",
        "switch to another model now",
        "too many requests",
    )
    return any(marker in lowered for marker in markers)


def run_codex_batch(batch, args, schema_path: Path, workdir: Path, batch_index: int | None = None, total_batches: int | None = None):
    codex_command = resolve_codex_command()
    prompt = build_codex_prompt(batch)
    last_error = None
    if batch_index is not None and total_batches is not None:
        print(f"classifying batch {batch_index}/{total_batches} with codex", file=sys.stderr)
    models = normalize_codex_models(args.codex_model, args.codex_fallback_models)
    for model_index, model_name in enumerate(models):
        for attempt in range(1, args.codex_retries + 2):
            with tempfile.NamedTemporaryFile("w+", encoding="utf-8", suffix=".json", delete=False) as handle:
                output_path = Path(handle.name)
            try:
                command = [
                    codex_command,
                    "exec",
                    "--skip-git-repo-check",
                    "--ephemeral",
                    "--color",
                    "never",
                    "-m",
                    model_name,
                    "-c",
                    f'model_reasoning_effort="{args.codex_reasoning_effort}"',
                    "--output-schema",
                    str(schema_path),
                    "-o",
                    str(output_path),
                    "-",
                ]
                result = subprocess.run(
                    command,
                    input=prompt,
                    text=True,
                    capture_output=True,
                    cwd=workdir,
                    timeout=args.codex_timeout_sec,
                    check=False,
                    encoding="utf-8",
                )
                if result.returncode != 0:
                    stdout_tail = result.stdout[-2000:].strip()
                    stderr_tail = result.stderr[-2000:].strip()
                    raise RuntimeError(
                        f"Codex batch classification failed for model {model_name!r} with exit code "
                        f"{result.returncode}. stdout_tail={stdout_tail!r} stderr_tail={stderr_tail!r}"
                    )
                raw_output = output_path.read_text(encoding="utf-8")
                return parse_codex_batch_output(raw_output, len(batch), model_name)
            except (OSError, subprocess.TimeoutExpired, RuntimeError) as exc:
                last_error = exc
            finally:
                output_path.unlink(missing_ok=True)

            if is_codex_model_capacity_error(str(last_error)) and model_index + 1 < len(models):
                next_model = models[model_index + 1]
                print(
                    f"falling back from codex model {model_name} to {next_model} after capacity error: {last_error}",
                    file=sys.stderr,
                )
                break

            if attempt <= args.codex_retries:
                print(
                    f"retrying codex batch with model {model_name} after failure {attempt}/{args.codex_retries + 1}: {last_error}",
                    file=sys.stderr,
                )
        else:
            continue

    raise RuntimeError(f"Codex classification failed across models {models}: {last_error}")


def classify_note_entries_codex(note_entries, args):
    classifications = []
    workdir = Path.cwd()
    total_batches = (len(note_entries) + args.codex_batch_size - 1) // args.codex_batch_size if note_entries else 0
    with tempfile.TemporaryDirectory(prefix="anki_kiku_nsfw_") as tempdir:
        schema_path = Path(tempdir) / "codex_schema.json"
        schema_path.write_text(json.dumps(CODEX_OUTPUT_SCHEMA, ensure_ascii=False, indent=2), encoding="utf-8")
        batches = list(chunked(note_entries, args.codex_batch_size))
        if args.codex_parallelism <= 1 or len(batches) <= 1:
            for batch_index, batch in enumerate(batches, start=1):
                classifications.extend(
                    run_codex_batch(batch, args, schema_path, workdir, batch_index=batch_index, total_batches=total_batches)
                )
            return classifications

        print(
            f"classifying {len(note_entries)} notes in {total_batches} codex batches with parallelism {args.codex_parallelism}",
            file=sys.stderr,
        )
        ordered_results = [None] * len(batches)
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.codex_parallelism) as executor:
            future_map = {
                executor.submit(
                    run_codex_batch,
                    batch,
                    args,
                    schema_path,
                    workdir,
                    batch_index,
                    total_batches,
                ): batch_index - 1
                for batch_index, batch in enumerate(batches, start=1)
            }
            for future in concurrent.futures.as_completed(future_map):
                batch_slot = future_map[future]
                ordered_results[batch_slot] = future.result()
        for batch_result in ordered_results:
            classifications.extend(batch_result)
    return classifications


def classify_note_entries_regex(note_entries):
    classifications = []
    for entry in note_entries:
        is_nsfw, reasons, mode = classify_sentence_regex(entry["sentence"])
        classifications.append(
            {
                "nsfw": is_nsfw,
                "reasons": reasons,
                "reason_mode": mode,
                "confidence": None,
            }
        )
    return classifications


def iter_notes(url: str, query: str, batch_size: int):
    note_ids = invoke(url, "findNotes", query=query)
    for index in range(0, len(note_ids), batch_size):
        batch = note_ids[index : index + batch_size]
        for note in invoke(url, "notesInfo", notes=batch):
            yield note


def main():
    parser = argparse.ArgumentParser(description="Tag likely NSFW Kiku notes via AnkiConnect.")
    parser.add_argument("--url", default=URL_DEFAULT)
    parser.add_argument("--query", default=QUERY_DEFAULT)
    parser.add_argument("--tag", default=TAG_DEFAULT)
    parser.add_argument("--batch-size", type=int, default=100)
    parser.add_argument("--backend", choices=("codex", "regex"), default=CLASSIFIER_DEFAULT)
    parser.add_argument("--codex-model", default=CODEX_MODEL_DEFAULT)
    parser.add_argument("--codex-fallback-model", action="append", dest="codex_fallback_models", default=list(CODEX_FALLBACK_MODELS_DEFAULT))
    parser.add_argument("--codex-batch-size", type=int, default=CODEX_BATCH_SIZE_DEFAULT)
    parser.add_argument("--codex-parallelism", type=int, default=CODEX_PARALLELISM_DEFAULT)
    parser.add_argument("--codex-timeout-sec", type=int, default=CODEX_TIMEOUT_DEFAULT)
    parser.add_argument("--codex-retries", type=int, default=CODEX_RETRIES_DEFAULT)
    parser.add_argument("--codex-reasoning-effort", default=CODEX_REASONING_EFFORT_DEFAULT)
    parser.add_argument("--report-json", type=Path)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--no-sync-after-apply", action="store_true")
    args = parser.parse_args()

    try:
        note_entries = []
        total_notes = 0
        existing_tagged = 0

        for note in iter_notes(args.url, args.query, args.batch_size):
            total_notes += 1
            tags = set(note.get("tags", []))
            if args.tag in tags:
                existing_tagged += 1
            text = clean_text(note.get("fields", {}).get("Sentence", {}).get("value", ""))
            note_entries.append({"note_id": note["noteId"], "sentence": text, "tags": sorted(tags)})

        if args.backend == "codex":
            classifications = classify_note_entries_codex(note_entries, args)
        else:
            classifications = classify_note_entries_regex(note_entries)

        matches = []
        note_ids_to_tag = []
        matched_sentences = set()
        for entry, classification in zip(note_entries, classifications):
            if not classification["nsfw"]:
                continue
            if args.tag in entry["tags"]:
                continue
            note_ids_to_tag.append(entry["note_id"])
            matched_sentences.add(entry["sentence"])
            matches.append(
                {
                    "note_id": entry["note_id"],
                    "sentence": entry["sentence"],
                    "reason_mode": classification["reason_mode"],
                    "model": classification.get("model"),
                    "reasons": classification["reasons"],
                    "confidence": classification["confidence"],
                    "existing_tags": entry["tags"],
                }
            )

        report = {
            "query": args.query,
            "tag": args.tag,
            "backend": args.backend,
            "total_notes": total_notes,
            "unique_sentences": len({entry["sentence"] for entry in note_entries}),
            "existing_tagged_notes": existing_tagged,
            "matched_unique_sentences": len(matched_sentences),
            "matched_note_count": len(note_ids_to_tag),
            "matches": sorted(matches, key=lambda item: (item["sentence"], item["note_id"])),
        }
        if args.backend == "codex":
            report["codex_model"] = args.codex_model
            report["codex_fallback_models"] = args.codex_fallback_models
            report["codex_batch_size"] = args.codex_batch_size
            report["codex_reasoning_effort"] = args.codex_reasoning_effort
            report["codex_models_used"] = sorted({item["model"] for item in classifications if item.get("model")})

        if args.report_json:
            args.report_json.parent.mkdir(parents=True, exist_ok=True)
            args.report_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

        print(
            json.dumps(
                {
                    "query": report["query"],
                    "tag": report["tag"],
                    "backend": report["backend"],
                    "total_notes": report["total_notes"],
                    "unique_sentences": report["unique_sentences"],
                    "existing_tagged_notes": report["existing_tagged_notes"],
                    "matched_unique_sentences": report["matched_unique_sentences"],
                    "matched_note_count": report["matched_note_count"],
                    "sample_matches": [
                        {
                            "note_id": item["note_id"],
                            "sentence": item["sentence"],
                            "model": item["model"],
                            "reasons": item["reasons"],
                            "confidence": item["confidence"],
                            "existing_tags": item["existing_tags"],
                        }
                        for item in report["matches"][:25]
                    ],
                },
                ensure_ascii=False,
                indent=2,
            )
        )

        if args.apply:
            if note_ids_to_tag:
                invoke(args.url, "addTags", notes=note_ids_to_tag, tags=args.tag)
            print(json.dumps({"applied_tag": args.tag, "tagged_note_count": len(note_ids_to_tag)}, ensure_ascii=False))

            if not args.no_sync_after_apply:
                try:
                    invoke(args.url, "sync")
                except RuntimeError as exc:
                    raise RuntimeError(
                        "Tagging completed but AnkiConnect sync failed after apply: "
                        f"{exc}. Local tags may already be applied."
                    ) from exc
                print(json.dumps({"sync_after_apply": True, "sync_result": "ok"}, ensure_ascii=False))
        return 0
    except RuntimeError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False, indent=2))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
