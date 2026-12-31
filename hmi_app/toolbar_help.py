"""ツールバー各アイコンの右クリック使い方説明メニュー"""

import weakref

from PyQt6.QtCore import QPoint, Qt, QTimer
from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QToolButton,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from hmi_app.icons import get_svg_icon
from hmi_app.theme import get_ui_font_scale, scale_qss_fonts, scale_ui_pt

# 線種・図形種・塗りモードの現在選択中補足説明
_LINE_OPTION_TIPS = {
    "line": "真っ直ぐな線を引きます。Shiftキー併用で水平・垂直・45°に固定できます。",
    "arrow": "片側に矢印の付いた線を引きます。指したい方向へ向けてドラッグしてください。",
    "double_arrow": "両端に矢印の付いた線を引きます。距離や対比を示すのに便利です。",
    "curve_arrow": "曲線矢印です。作成後に中央のオレンジ色の丸をつまんで曲げられます。",
    "elbow_arrow": "L字・クランク折れ線矢印です。中央のオレンジ色の丸で角の位置を変えられます。",
    "freehand": "マウスを動かした軌跡をそのまま自由な線で描けます。",
    "marker": "半透明の蛍光ペンです。Shiftキー併用で真っ直ぐなマーカーを引けます。",
    "dimension": "長さを自動表示する計測線です。編集メニューの縮尺設定でmm/cm/m換算もできます。",
}

_SHAPE_OPTION_TIPS = {
    "rect": "四角形を描きます。Shiftキー併用で正方形になります。",
    "rounded_rect": "角が丸い四角形を描きます。ボタンや入力欄の強調に見やすい形です。",
    "ellipse": "丸・楕円を描きます。Shiftキー併用で正円になります。",
    "triangle": "三角形を描きます。",
    "diamond": "ひし形を描きます。",
    "pentagon": "五角形を描きます。",
    "hexagon": "六角形を描きます。",
    "star": "星形を描きます。",
    "cloud": "雲形の囲み枠を描きます。",
    "jp_corner_bracket": "日本語のカギ括弧「 」をペアで囲み表示します。",
    "jp_corner_open": "左上のカギ括弧「だけを配置します。",
    "jp_corner_close": "右下のカギ括弧 」だけを配置します。",
    "bracket_lr": "左右の角括弧 [ ] をペアで配置します。",
    "bracket_left": "左側の角括弧 [ を配置します。",
    "bracket_right": "右側の角括弧 ] を配置します。",
    "bracket_tb": "上下の角括弧をペアで配置します。",
    "bracket_top": "上向きの角括弧を配置します。",
    "bracket_bottom": "下向きの角括弧を配置します。",
    "brace_lr": "左右の波括弧 { } をペアで配置します。",
    "brace_left": "左側の波括弧 { を配置します。",
    "brace_right": "右側の波括弧 } を配置します。",
    "brace_tb": "上下の波括弧をペアで配置します。",
    "brace_top": "上側の波括弧を配置します。",
    "brace_bottom": "下側の波括弧を配置します。",
    "corner_frame": "四隅のL字フレームで対象をスッキリ囲みます。",
    "check": "OK・確認済みのチェックマーク（✓）を描きます。",
    "cross": "NG・削除箇所のバツ印（✕）を描きます。",
    "block_arrow_right": "右向きの太矢印を描きます。",
    "block_arrow_left": "左向きの太矢印を描きます。",
    "block_arrow_up": "上向きの太矢印を描きます。",
    "block_arrow_down": "下向きの太矢印を描きます。",
    "mosaic": "ドラッグした範囲にモザイク目隠しをかけます（後から移動・削除可）。",
    "blur": "ドラッグした範囲にすりガラス風のぼかしをかけます（後から移動・削除可）。",
    "stamp": "クリックするたびに 1, 2, 3... と自動で番号が増える連番スタンプを置きます。",
    "label_stamp": "クリックで「重要」「OK」「NG」などの定型ラベルスタンプを置きます。",
    "spotlight": "囲んだ部分だけ明るく残し、周囲を暗くして視線を集中させます。",
    "magnifier": "囲んだ部分を2〜4倍に拡大表示します。水色丸を引くと引き出し拡大できます。",
}

_FILL_MODE_TIPS = (
    "枠線のみを描画します。内側は透明になり、中の文字などをクリックしやすい設定です。",
    "図形やテキスト背景を指定した「背景・塗色」でしっかり塗りつぶします。",
    "指定した「背景・塗色」を半透明にして重ねます。下の文字を見せつつ強調できます。",
)

# ツールバー全アイコン・コントロールの使い方説明辞書
TOOLBAR_HELP_DEFS = {
    # --- メニューバー右端 ---
    "toolbar_help_hint": {
        "title": "右クリックで使い方説明",
        "icon": "info",
        "shortcut": "右クリック",
        "summary": "画面上の各アイコン・ボタン・選択欄を右クリックすると、役割や使い方をその場で確認できます。",
        "steps": (
            "ツールバー（1段目・2段目）、メニューバー右端、タブバー右端、ステータスバーのアイコンを右クリックします。",
            "グレー表示で一時的に押せないボタンや、PDF検索バー・文字選択バー・各パネルのボタンでも説明が出ます。",
        ),
        "tip": "右横の「ボタン・説明 － 100% ▾ ＋」はツールバー等の文字サイズ、「画像・PDF」は開いているファイルの拡大縮小です。",
        "help_query": "",
    },
    "ui_font_scale": {
        "title": "ボタン・説明の文字サイズ（アプリ画面）",
        "icon": "type",
        "shortcut": "",
        "summary": "ツールバー・メニュー・右クリック説明カード・ヘルプ画面・ヒントバー等の文字サイズを一括で調整します（開いている画像やPDFの倍率は変わりません）。",
        "steps": (
            "「－」「＋」ボタンをクリックすると 10% ずつ小さく／大きくできます。",
            "中央の「100% ▾」をクリックすると 85%〜150% のプリセットやスライダー調整画面を開けます。",
        ),
        "tip": "開いている画像やPDFを拡大したいときは、右隣の「画像・PDF」枠の虫眼鏡ボタンを使ってください。設定保存で次回起動時も保持されます。",
        "help_query": "文字サイズ",
    },
    "zoom_group": {
        "title": "画像・PDFの表示倍率（ファイル拡大）",
        "icon": "zoom_in",
        "shortcut": "Ctrl + ホイール",
        "summary": "開いている画像やPDFファイル自体の表示倍率を拡大・縮小します（ツールバーや説明文の文字サイズは変わりません）。",
        "steps": (
            "虫眼鏡（－／＋）で縮小・拡大、「100%」で等倍表示、「全体」で画面にぴったり合わせて表示できます。",
            "Ctrlキーを押しながらマウスホイールを回しても拡大・縮小できます。",
        ),
        "tip": "ツールバーや説明文の文字サイズを変えたいときは、左隣の緑色の「ボタン・説明」枠を使ってください。",
        "help_query": "拡大",
    },
    "zoom_out": {
        "title": "縮小表示",
        "icon": "zoom_out",
        "shortcut": "Ctrl + -",
        "summary": "キャンバスやPDFの表示倍率を小さくして広い範囲を見渡せます。",
        "steps": (
            "クリックするたびに段階的に縮小します。",
            "Ctrlキーを押しながらマウスホイールを下へ回しても縮小できます。",
        ),
        "tip": "元の等倍サイズへ戻すときは隣の「100%」ボタンを押してください。",
        "help_query": "拡大",
    },
    "zoom_in": {
        "title": "拡大表示",
        "icon": "zoom_in",
        "shortcut": "Ctrl + +",
        "summary": "細かい文字や図形の角をアップで表示し、精密な注釈を書きやすくします。",
        "steps": (
            "クリックするたびに段階的に拡大します。",
            "Ctrlキーを押しながらマウスホイールを上へ回しても拡大できます。",
        ),
        "tip": "Spaceキーを押しながらドラッグすると表示位置を自由に動かせます。",
        "help_query": "拡大",
    },
    "zoom_reset": {
        "title": "100% 表示（等倍）",
        "icon": "zoom_in",
        "shortcut": "Ctrl + 0",
        "summary": "表示倍率を等倍（100%）に戻します。",
        "steps": (
            "クリックすると画像本来のサイズ基準（100%）で表示されます。",
        ),
        "tip": "画面全体の大きさに合わせたいときは右隣の「全体」を使ってください。",
        "help_query": "拡大",
    },
    "fit_to_view": {
        "title": "全体表示",
        "icon": "fit",
        "shortcut": "Ctrl + 9",
        "summary": "現在のウィンドウの大きさに合わせて、画像や現在ページがぴったり収まるように表示します。",
        "steps": (
            "クリックすると縦横比を保ったまま最適な倍率へ自動調整されます。",
        ),
        "tip": "連続スクロールPDFでは、いま表示中のページが画面に収まる倍率に揃います。",
        "help_query": "全体",
    },
    "prev_page": {
        "title": "前のページへ移動",
        "icon": "chevron_left",
        "shortcut": "PageUp",
        "summary": "複数ページPDFや複数ページプロジェクト（.hwi）で1つ前のページへ移動します。",
        "steps": (
            "クリックすると前のページが表示されます。",
            "ページ移動方式によってはホイールやサムネイルでも移動できます。",
        ),
        "tip": "1ページのみの画像や先頭ページではグレー表示になります。",
        "help_query": "PDF",
    },
    "page_jump": {
        "title": "ページ番号指定移動",
        "icon": "list_panel",
        "shortcut": "",
        "summary": "現在のページ番号と総ページ数を表示します。クリックして好きなページへ直接移動できます。",
        "steps": (
            "クリックして表示された入力欄にページ番号を入力し、OKを押します。",
        ),
        "tip": "ページ数の多いPDFで目的のページへ素早く飛ぶときに便利です。",
        "help_query": "PDF",
    },
    "next_page": {
        "title": "次のページへ移動",
        "icon": "chevron_right",
        "shortcut": "PageDown",
        "summary": "複数ページPDFや複数ページプロジェクト（.hwi）で1つ次のページへ移動します。",
        "steps": (
            "クリックすると次のページが表示されます。",
        ),
        "tip": "最終ページや1ページのみの画像ではグレー表示になります。",
        "help_query": "PDF",
    },
    "page_nav": {
        "title": "ページ移動方法の切り替え",
        "icon": "list_panel",
        "shortcut": "",
        "summary": "複数ページPDFを表示・移動する方法（連続スクロール・サムネイル・ホイール等）を切り替えます。",
        "steps": (
            "左クリックしてメニューから好みの移動方法を選びます。",
            "左側サムネイル一覧の表示／非表示もここで切り替えられます。",
        ),
        "tip": "変更した設定を次回以降も使うには右隣の「設定保存」をクリックしてください。",
        "help_query": "PDF",
    },
    "save_settings": {
        "title": "設定を保存",
        "icon": "settings",
        "shortcut": "",
        "summary": "現在の環境設定・描画既定値・ウィンドウ位置などを設定ファイルへ保存します。",
        "steps": (
            "設定を変更したあと、このボタンを押して保存します（自動保存はされません）。",
            "アプリと同じフォルダの HandwrittenImageMiya_settings.json に書き込まれます。",
        ),
        "tip": "ボタンに「●」が付いているときは未保存の設定変更があります。",
        "help_query": "設定",
    },
    # --- 1段目ツールバー ---
    "save": {
        "title": "上書き保存",
        "icon": "save",
        "shortcut": "Ctrl + S",
        "summary": "開いているファイルをそのまま現在の場所・形式へ上書き保存します。",
        "steps": (
            "クリックすると現在の注釈を反映して保存します。",
            "元画像への初回保存時や未保存の新規ファイルでは確認画面・保存先画面が表示されます。",
        ),
        "tip": "「上書き禁止中」のタブでは元ファイル保護のため「名前を付けて保存」へ案内されます。",
        "help_query": "保存",
    },
    "overwrite_protect": {
        "title": "上書き禁止の切り替え",
        "icon": "lock",
        "shortcut": "",
        "summary": "元ファイルへの誤った直接上書きを防ぎます。右横の「▾」から種別ごとの初期設定も変えられます。",
        "steps": (
            "ボタン本体をクリックすると、いま開いているタブの保護ON／OFFを切り替えます。",
            "右横の「▾」をクリックするとPDF・画像・プロジェクト(.hwi)の初期設定を選べます。",
        ),
        "tip": "PDFは初期設定で「上書き禁止中」になっており、タブ名にも鍵マークが付きます。",
        "help_query": "上書き",
    },
    "save_as": {
        "title": "名前を付けて保存",
        "icon": "save_as",
        "shortcut": "Ctrl + Shift + S",
        "summary": "元のファイルを残したまま、別のファイル名や形式（JPG / PNG / PDF 等）で保存します。",
        "steps": (
            "クリックして保存先フォルダ・ファイル名・形式を選び保存します。",
        ),
        "tip": "ファイル容量を小さくしたいときは隣の「容量変更」を使うと便利です。",
        "help_query": "保存",
    },
    "save_as_resize": {
        "title": "容量を変更して保存",
        "icon": "shrink",
        "shortcut": "",
        "summary": "画質・解像度・縮小率・目標容量を調整して、軽いPDFやJPG/PNG/.hwiとして保存します。",
        "steps": (
            "クリックすると容量設定画面が開きます。「高画質」「バランス」「軽量」「最小」なども選べます。",
            "予測サイズを確認して保存ボタンを押すと、容量入りのファイル名案で保存先を選べます。",
        ),
        "tip": "保存完了後は保存先フォルダが開き、作ったファイルが選択状態で表示されます。",
        "help_query": "容量",
    },
    "save_project": {
        "title": "プロジェクト保存（.hwi）",
        "icon": "package",
        "shortcut": "Ctrl + P",
        "summary": "描いた矢印・文字・吹き出し・スタンプなどを後から動かせる状態で専用ファイル（.hwi）に保存します。",
        "steps": (
            "クリックして .hwi ファイルとして保存します（複数ページPDFもまとめて保存可能）。",
            "後日その .hwi を開けば、注釈を自由に修正・追加できます。",
        ),
        "tip": "相手へ送るだけの完成版は JPG / PNG / PDF、編集用の控えは .hwi と使い分けると安心です。",
        "help_query": "プロジェクト",
    },
    "save_all_tabs": {
        "title": "全タブまとめ保存",
        "icon": "layers",
        "shortcut": "Ctrl + Shift + P",
        "summary": "いま開いているすべてのタブを左から順に、1つのPDFまたは1つの .hwi にまとめて保存します。",
        "steps": (
            "必要なタブをすべて開いた状態でクリックします。",
            "共有用ならPDF形式、後でタブごと再開する編集用なら .hwi 形式を選んで保存します。",
        ),
        "tip": "複数タブはドラッグやタブバー右上の「⇅」ボタンで順番を先に並べ替えておけます。",
        "help_query": "まとめ",
    },
    "file_tools": {
        "title": "回転 / 分割 / 結合 / 変換",
        "icon": "split_merge",
        "shortcut": "",
        "summary": "PDFや各種画像（JPG / PNG / HEIC / AVIF / TIFF等）を結合・分割・抽出・回転・形式変換する専用画面を開きます。",
        "steps": (
            "クリックして「結合・連結」「PDF分割・抽出・整理」「一括回転・反転・変換」の3タブから目的の作業を選びます。",
        ),
        "tip": "PDFの結合・分割は画質を劣化させずに高速処理されます。",
        "help_query": "分割",
    },
    "ocr_pdf": {
        "title": "文字認識してPDF化（OCR・データ化）",
        "icon": "scan_text",
        "shortcut": "",
        "summary": "手書きやスキャンされたPDF・画像を文字認識し、活字と整った罫線・枠・丸・矢印の白紙PDF（または清書テキストPDF・検索可能PDF）へ新しく変換します。",
        "steps": (
            "現在のタブ全体または外部ファイルを選び、認識方式（初期設定は高精度・完全オフラインのRapidOCR。軽量のWindows標準OCRも選択可）を指定して「文字認識を実行」を押します。",
            "確認欄で誤認識した文字を手直しし、出力形式（初期設定は元の手書き画像を貼らない「活字・罫線PDF」）を選んで「新しいタブで開く」または「新しいPDFとして保存...」を押します。",
        ),
        "tip": "対象ファイルの特徴（テキストPDF・白背景・薄鉛筆・影・傾き・表形式・赤/青インク）を事前解析し、そのファイル向けのおすすめ設定と判定理由を自動表示します。各項目は個別に変更でき、「このファイルに合わせて自動設定」や「おすすめ設定に戻す」でいつでも復元できます。",
        "help_query": "OCR",
    },
    "open": {
        "title": "ファイルを開く",
        "icon": "folder_open",
        "shortcut": "Ctrl + O",
        "summary": "画像（PNG / JPG / HEIC / WebP / TIFF等）・PDF・プロジェクト（.hwi）を新しいタブで開きます。",
        "steps": (
            "クリックしてファイルを選びます（複数ファイルをまとめて選択することもできます）。",
            "アプリ画面へファイルをドラッグ＆ドロップしても開けます。",
        ),
        "tip": "すでに開いている同じファイルを選ぶと、二重に開かず元のタブへ切り替わります。",
        "help_query": "開く",
    },
    "capture": {
        "title": "画面撮影（キャプチャ）",
        "icon": "camera",
        "shortcut": "Ctrl + Shift + A",
        "summary": "パソコン画面の好きな範囲を切り取って撮影し、そのまま新しいタブで編集を始めます。",
        "steps": (
            "クリック後、撮影したい範囲をマウスでドラッグして離します（Enterで全画面）。",
            "複数モニターがある場合はTabキーで撮影対象モニターを切り替えられます。",
        ),
        "tip": "Ctrl+Shift+R を押すと、前回と同じ範囲を一発で再撮影できます。",
        "help_query": "撮影",
    },
    "copy_image": {
        "title": "完成画像をコピー",
        "icon": "clipboard_copy",
        "shortcut": "Ctrl + Shift + C",
        "summary": "注釈を書き込んだ完成画像をクリップボードへコピーします。",
        "steps": (
            "クリックしてコピーしたら、チャット・メール・Word・Excelなどで Ctrl+V を押すだけで貼り付けできます。",
        ),
        "tip": "ファイルを保存する手間なしで素早く相手へ共有できる便利なボタンです。",
        "help_query": "画像コピー",
    },
    "print": {
        "title": "印刷（プレビュー付き）",
        "icon": "printer",
        "shortcut": "Ctrl + Alt + P",
        "summary": "仕上がりを確認できる印刷プレビュー画面を開き、そのまま印刷やPDF出力を行えます。",
        "steps": (
            "クリックして右パネルでプリンター・部数・用紙サイズ・向き・対象ページなどを調整します。",
            "左側のプレビューで確認したら「印刷を実行」を押します。",
        ),
        "tip": "縦横のページが混在していても、自動90°回転をONにすると用紙いっぱいに揃えて印刷できます。",
        "help_query": "印刷",
    },
    "undo": {
        "title": "元に戻す（Undo）",
        "icon": "undo",
        "shortcut": "Ctrl + Z",
        "summary": "直前に行った描画・移動・削除などの操作を取り消して1つ前の状態に戻します。",
        "steps": (
            "クリックすると1操作ずつ戻ります（ボタンにマウスを置くと直前の操作内容と残り件数が出ます）。",
        ),
        "tip": "戻しすぎた場合は隣の「進む」（Ctrl+Y）でやり直せます。",
        "help_query": "戻す",
    },
    "redo": {
        "title": "やり直す（Redo）",
        "icon": "redo",
        "shortcut": "Ctrl + Y",
        "summary": "「戻る」で取り消した操作をもう一度適用し直します。",
        "steps": (
            "クリックすると1操作ずつ進みます（Ctrl+Shift+Z でも操作できます）。",
        ),
        "tip": "取り消し後に新しい操作を行うとやり直し履歴はリセットされます。",
        "help_query": "戻す",
    },
    "copy": {
        "title": "コピー",
        "icon": "copy",
        "shortcut": "Ctrl + C",
        "summary": "選択中の注釈アイテム、またはPDF文字選択ツールで選んだ文字をコピーします。",
        "steps": (
            "注釈またはPDF文字を選んでクリックします。",
            "注釈は同じタブだけでなく別のタブへも Ctrl+V で貼り付けできます。",
        ),
        "tip": "完成画像そのものを送りたいときは「画像コピー」（Ctrl+Shift+C）を使ってください。",
        "help_query": "コピー",
    },
    "cut": {
        "title": "切り取り",
        "icon": "scissors",
        "shortcut": "Ctrl + X",
        "summary": "選択中の注釈アイテムをコピーして元の場所から削除します。",
        "steps": (
            "移動したい注釈を選んでクリックし、貼り付けたいページや別タブで Ctrl+V を押します。",
        ),
        "tip": "誤って切り取った場合は「戻る」（Ctrl+Z）ですぐ復元できます。",
        "help_query": "切り取り",
    },
    "paste": {
        "title": "貼り付け",
        "icon": "paste",
        "shortcut": "Ctrl + V",
        "summary": "コピー・切り取りした注釈や、クリップボードにある画像・スクリーンショットを貼り付けます。",
        "steps": (
            "貼り付け先のタブやページを開いてクリックします。",
            "空のタブに注釈を貼り付ける場合は自動で白紙キャンバスが作られます。",
        ),
        "tip": "直前のコピー元（アプリ内注釈／外部画像）を自動判別して貼り付けます。",
        "help_query": "貼り付け",
    },
    "delete": {
        "title": "削除",
        "icon": "trash",
        "shortcut": "Delete",
        "summary": "選択中の注釈、またはPDF文字選択範囲にあるマーカー・下線・取消線・目隠しを削除します。",
        "steps": (
            "消したい注釈を「選択」で選ぶか、文字選択ツールでマーカー等の箇所を選択してクリックします。",
        ),
        "tip": "Delete / Backspace キーでも同じ削除ができ、Ctrl+Z で元に戻せます。",
        "help_query": "削除",
    },
    "edit_extra": {
        "title": "その他の編集メニュー",
        "icon": "edit_sliders",
        "shortcut": "",
        "summary": "複製・全選択・グループ化・書式コピー・整列・画像連結・枠線/影・書類補正・回転・スタンプ設定などをまとめたメニューです。",
        "steps": (
            "左クリックして表示される一覧から使いたい編集機能を選びます。",
        ),
        "tip": "よく使う「外周枠線・影」「書類を見やすく補正」「画像の回転」などもここから素早く呼べます。",
        "help_query": "整列",
    },
    # --- 2段目ツールバー ---
    "select": {
        "title": "選択・移動ツール",
        "icon": "cursor",
        "shortcut": "V / Esc",
        "summary": "注釈の選択・移動・サイズ変更・回転・文字再編集を行う基本ツールです。",
        "steps": (
            "注釈をクリックして選択し、ドラッグで移動します。何もない場所をドラッグすると複数まとめて囲み選択できます。",
            "四隅の青四角でサイズ変更、上部緑丸で回転、ダブルクリックで文字や吹き出しを再編集できます。",
        ),
        "tip": "ほかのツール使用中に右クリックするかEscキーを押すと、このツールへすぐ戻れます。",
        "help_query": "選択",
    },
    "pdf_text_select": {
        "title": "PDF文字選択ツール",
        "icon": "pdf_text",
        "shortcut": "X",
        "summary": "テキスト情報を含むPDF上の文字を選び、コピーやマーカー・下線・取消線・目隠し・削除ができます。",
        "steps": (
            "PDF上の文字をドラッグして選択します（ダブルクリックで単語、トリプルクリックで1行、Ctrl+Aで全選択）。",
            "選択直後に近くへ出るバーから「コピー」「マーカー」「下線」「取消線」「目隠し」「削除」を選べます。",
        ),
        "tip": "スキャン画像のみのPDFは文字データが無いため選択できません。",
        "help_query": "文字選択",
    },
    "line": {
        "title": "線・矢印・マーカーツール",
        "icon": "line",
        "shortcut": "L / A / K / J / P / H",
        "summary": "直線・矢印・両矢印・カーブ矢印・折れ線矢印・曲線・蛍光マーカー・寸法線を描きます。",
        "steps": (
            "右隣のリストから線の種類を選び、キャンバス上をドラッグして描画します。",
            "Shiftキーを押しながらドラッグすると水平・垂直・45°にまっすぐ揃えられます。",
        ),
        "tip": "カーブ矢印・折れ線矢印は、作成後に選択すると中央のオレンジ丸で曲げられます。",
        "help_query": "矢印",
    },
    "line_combo": {
        "title": "線の種類の選択",
        "icon": "line",
        "shortcut": "",
        "summary": "「線」ツールで描く種類（直線・矢印・カーブ矢印・折れ線矢印・手描き・マーカー・寸法線）を選びます。",
        "steps": (
            "クリックして使いたい線種を選ぶと、自動で「線」ツールに切り替わります。",
        ),
        "tip": "色や太さは右側の「線・枠の色」「太さ:」からいつでも変更できます。",
        "help_query": "矢印",
    },
    "shape": {
        "title": "図形・目隠し・スタンプ・強調",
        "icon": "shapes",
        "shortcut": "R / O / M / U / N / G / S / Z",
        "summary": "四角・丸・括弧・記号・モザイク・ぼかし・連番/定型スタンプ・スポットライト・ルーペを描きます。",
        "steps": (
            "右隣のリストから種類を選び、ドラッグして範囲を指定します（スタンプ類はクリック配置）。",
            "Shiftキーを押しながら描くと正方形・正円などの比率に揃えられます。",
        ),
        "tip": "右隣の「塗り:」で透過（枠のみ）・塗りつぶし・半透明塗りを切り替えられます。",
        "help_query": "図形",
    },
    "shape_combo": {
        "title": "図形・記号・特殊機能の選択",
        "icon": "shapes",
        "shortcut": "",
        "summary": "基本図形、カギ括弧・角括弧・波括弧、チェック/バツ、モザイク/ぼかし、スタンプ、注目枠、ルーペを選びます。",
        "steps": (
            "クリックして種類を選ぶと、自動で「図形」ツールに切り替わります。",
        ),
        "tip": "個人情報隠しには「モザイク」や「ぼかし」、注目箇所には「スポットライト」や「ルーペ」が最適です。",
        "help_query": "図形",
    },
    "text": {
        "title": "文字（テキスト）ツール",
        "icon": "type",
        "shortcut": "T",
        "summary": "見出しや説明コメントを好きな位置に配置します。",
        "steps": (
            "クリックすると編集箇所を避けて端に入力画面が開きます。文字を入力して確定（Ctrl+Enter）します。",
            "確定後にキャンバス上の置きたい場所をクリックすると配置され、そのまま連続追加できます。",
        ),
        "tip": "入力中もキャンバス上へリアルタイムで反映され、文字サイズや背景枠の有無を調整できます。",
        "help_query": "文字",
    },
    "callout": {
        "title": "吹き出し（コールアウト）ツール",
        "icon": "callout",
        "shortcut": "B",
        "summary": "指したい場所へ向く矢印しっぽ付きのコメント吹き出しを1回で作成します。",
        "steps": (
            "指し示したい点からコメントを置きたい位置へドラッグして離します。",
            "表示された入力画面で文字を入力し、Ctrl+Enter（または確定ボタン）で作成します。",
        ),
        "tip": "入力中もリアルタイムで枠サイズや文字サイズを調整でき、作成後も角ハンドルや先端を動かせます。",
        "help_query": "吹き出し",
    },
    "insert_image": {
        "title": "画像・PDFページの挿入",
        "icon": "image_plus",
        "shortcut": "",
        "summary": "いま開いているキャンバス上へ、別の画像やPDFページを注釈オブジェクトとして重ねて貼り込みます。",
        "steps": (
            "クリックして挿入したいファイルを選びます。",
            "挿入後はサイズ変更・移動・回転ができ、右クリックから枠線や影の追加も可能です。",
        ),
        "tip": "署名やはんこ画像を透過して登録・押印したい場合は「描画」メニューのスタンプ登録も便利です。",
        "help_query": "画像挿入",
    },
    "crop": {
        "title": "切り抜き（トリミング）ツール",
        "icon": "crop",
        "shortcut": "C",
        "summary": "残したい範囲だけを選んで画像の不要な外側を切り落とします。",
        "steps": (
            "残したい範囲をドラッグして囲み、四隅や辺で微調整します。",
            "Enterキー、ダブルクリック、または下に出る確定ボタンで切り抜きます。",
        ),
        "tip": "切り抜き後に元へ戻したいときは「戻る」（Ctrl+Z）を使えます。",
        "help_query": "切り抜き",
    },
    "margin": {
        "title": "余白調整ツール",
        "icon": "margin",
        "shortcut": "",
        "summary": "画像の上下左右にドラッグで余白を広げたり、広げた余白を元へ縮めたりできます。",
        "steps": (
            "画像の周囲に表示される青いバーを外側へドラッグして余白を広げます。",
            "内側へドラッグすると広げた余白を削って詰められます。",
        ),
        "tip": "余白の色は「背景・塗色」で変えられます。元画像の内側まで切りたい場合は「切抜」を使ってください。",
        "help_query": "余白",
    },
    "eraser": {
        "title": "消しゴムツール",
        "icon": "eraser",
        "shortcut": "E",
        "summary": "画面上をなぞって触れた注釈アイテムをまとめて素早く消去します。",
        "steps": (
            "消したい注釈の上を左ドラッグでなぞると消去されます。",
            "右側の「太さ:」を変えると消しゴムの円の大きさも連動して変わります。",
        ),
        "tip": "背景画像そのものは消えず、描いた注釈だけ消えます。消しすぎたら Ctrl+Z で戻せます。",
        "help_query": "消しゴム",
    },
    "pen_color": {
        "title": "線・枠の色",
        "icon": "palette",
        "shortcut": "",
        "summary": "線・矢印・図形枠・吹き出し枠・スタンプなどの色を設定します（選択中の注釈にもすぐ反映）。",
        "steps": (
            "クリックするとミニパレット（16色・スポイト保存色・最近使った色・お気に入り）が開きます。",
            "さらに細かい色を作りたいときはメニュー内の「もっと細かく選ぶ...」を押してください。",
        ),
        "tip": "現在のツールや選択中の注釈に合わせてボタン名が「線の色」「枠の色」「スタンプ色」へ変わります。",
        "help_query": "色",
    },
    "text_color": {
        "title": "文字の色",
        "icon": "palette",
        "shortcut": "",
        "summary": "文字ツール・吹き出し・スタンプの文字色を設定します（選択中の注釈にもすぐ反映）。",
        "steps": (
            "クリックしてパレットから好きな色を選ぶと、選択中の文字やこれからの入力色が変わります。",
        ),
        "tip": "「スポイト」で取得した色もパレット内の候補から1クリックで選べます。",
        "help_query": "色",
    },
    "brush_color": {
        "title": "背景・塗色",
        "icon": "palette",
        "shortcut": "",
        "summary": "図形の塗りつぶし色、文字や吹き出しの背景色、余白の色を設定します。",
        "steps": (
            "クリックして色を選びます。透過状態だった図形でも色を選ぶと分かりやすく塗り反映されます。",
        ),
        "tip": "文字や吹き出しを選ぶと「背景の色」、余白ツールでは「余白の色」にボタン名が切り替わります。",
        "help_query": "色",
    },
    "fill_mode": {
        "title": "塗りモード（透過 / 塗りつぶし / 半透明）",
        "icon": "palette",
        "shortcut": "",
        "summary": "図形やテキスト背景を枠のみ（透過）にするか、塗りつぶし・半透明塗りに戻すかを選びます。",
        "steps": (
            "クリックして「透過(枠)」「塗りつぶし」「半透明塗り」から選びます。",
            "図形を選択している状態で変えると、その場で見た目が変わります。",
        ),
        "tip": "半透明塗りにすると、元の文字を読みやすく残しながら色付け強調ができます。",
        "help_query": "塗り",
    },
    "pen_width": {
        "title": "線の太さ / 消しゴムサイズ",
        "icon": "edit_sliders",
        "shortcut": "[ / ]",
        "summary": "線・矢印・図形の枠線・消しゴムの太さ（px）を指定します。",
        "steps": (
            "一覧から選ぶか数値を直接入力します。右横の「▲」「▼」ボタン（長押し可）でリアルタイムに増減できます。",
            "選択中の注釈がある場合は、その太さにも即座に反映されます。",
        ),
        "tip": "キーボードの「[」「]」キーでも1段階ずつ細く／太くできます。",
        "help_query": "太さ",
    },
    "font_size": {
        "title": "文字サイズ（pt）",
        "icon": "type",
        "shortcut": "",
        "summary": "文字ツールや吹き出しの文字サイズ（pt）を指定します。",
        "steps": (
            "一覧から選ぶか数値を直接入力します。右横の「▲」「▼」ボタン（長押し可）でリアルタイムに増減できます。",
            "選択中の文字や吹き出しがある場合は、その大きさにも即座に反映されます。",
        ),
        "tip": "入力欄を右クリックしたときは通常の切り取り・コピー・貼り付けメニューが使えます。",
        "help_query": "文字",
    },
    "eyedropper": {
        "title": "スポイト（色取得）ツール",
        "icon": "eyedropper",
        "shortcut": "I",
        "summary": "画像やPDF上の色を吸い取って、各色選択メニューの候補（最大12色）に保存します。",
        "steps": (
            "画像上の取りたい色を左クリックすると候補に保存されます（そのまま連続で何色でも取得可）。",
            "取得した色はすぐ各色へ上書きされないため、後から各色ボタンのパレット内で選んで使えます。",
        ),
        "tip": "設定保存を押すと保存したスポイト色も次回起動時まで保持されます。",
        "help_query": "スポイト",
    },
    # --- タブバー右端 ---
    "canvas_menu": {
        "title": "操作メニュー（右クリック代替）",
        "icon": "menu",
        "shortcut": "",
        "summary": "キャンバス上の右クリックメニューと同じ操作一覧をボタンから開きます。",
        "steps": (
            "クリックすると最前面/最背面、コピー/切取/貼付、整列、図形固有設定、グループ化、削除などを選べます。",
        ),
        "tip": "ノートPCのタッチパッドなど右クリックしづらい環境でも全操作を呼び出せます。",
        "help_query": "操作メニュー",
    },
    "tab_sort": {
        "title": "タブの並べ替え",
        "icon": "sort",
        "shortcut": "",
        "summary": "複数開いているタブの順番をファイル名・更新日時・種類・サイズ・ページ数などで一括並べ替えします。",
        "steps": (
            "タブを2つ以上開いた状態でクリックし、並べ替え基準と昇順／降順を選びます。",
        ),
        "tip": "タブを1つしか開いていないときは無効表示になります。個別の順番入れ替えはタブをドラッグしても行えます。",
        "help_query": "並べ替え",
    },
    "add_tab": {
        "title": "新しいタブを開く",
        "icon": "plus",
        "shortcut": "Ctrl + T",
        "summary": "新しい空のタブを追加します。別の画像やPDFを並べて作業したいときに使います。",
        "steps": (
            "クリックして新しいタブを作成し、ファイルを開く・画面撮影・貼り付けなどを行います。",
        ),
        "tip": "タブは Ctrl+W またはタブ右端の「×」で閉じられます。",
        "help_query": "タブ",
    },
    # --- ステータスバー・ヒントバー ---
    "status_zoom": {
        "title": "現在のズーム倍率",
        "icon": "zoom_in",
        "shortcut": "Ctrl + ホイール",
        "summary": "現在の表示倍率（%）を示します。",
        "steps": (
            "拡大・縮小はメニューバー右端の虫眼鏡ボタンや Ctrl+ホイールで行えます。",
        ),
        "tip": "100%へ戻すときは Ctrl+0、全体表示は Ctrl+9 が便利です。",
        "help_query": "拡大",
    },
    "status_canvas": {
        "title": "キャンバスサイズ・注釈数",
        "icon": "frame",
        "shortcut": "",
        "summary": "現在表示中の画像／ページのピクセルサイズと、書き込んだ注釈の合計数を表示します。",
        "steps": (
            "注釈を追加・削除すると件数がリアルタイムで更新されます。",
        ),
        "tip": "PDFの連続スクロール表示中は、ドキュメント全体の注釈確認にも注釈一覧パネル（Ctrl+Shift+L）が便利です。",
        "help_query": "キャンバス",
    },
    "status_coords": {
        "title": "マウスポインターの座標",
        "icon": "cursor",
        "shortcut": "",
        "summary": "キャンバス上での現在位置（横 X px, 縦 Y px）を表示します。",
        "steps": (
            "図形や文字を正確な位置へ揃えたいときの目安として確認できます。",
        ),
        "tip": "「表示」メニューの補助グリッドやスナップガイドを使うとさらに揃えやすくなります。",
        "help_query": "グリッド",
    },
    "hint_help": {
        "title": "全操作ガイド（ヘルプセンター）",
        "icon": "keyboard",
        "shortcut": "F1",
        "summary": "ショートカットキー一覧・全ツール解説・活用レシピをキーワード検索できるヘルプセンターを開きます。",
        "steps": (
            "クリックするとショートカット一覧タブが開きます。",
        ),
        "tip": "キーボードの F1 キーを押してもいつでも開けます。",
        "help_query": "",
    },
    "hint_close": {
        "title": "操作ヒントバーを隠す",
        "icon": "tab_close",
        "shortcut": "",
        "summary": "画面下のコンパクトなショートカット案内バーを非表示にしてキャンバスを広げます。",
        "steps": (
            "クリックするとバーが隠れます。再表示したいときは上部メニュー「表示」から戻せます。",
        ),
        "tip": "設定保存を押すと表示／非表示状態も次回起動時まで保持されます。",
        "help_query": "ヒント",
    },
    # --- PDF検索バー ---
    "pdf_search_prev": {
        "title": "前の検索候補へ移動",
        "icon": "chevron_left",
        "shortcut": "Shift + Enter",
        "summary": "PDF内検索で見つかった1つ前の箇所へジャンプして強調表示します。",
        "steps": (
            "検索欄に文字を入力した状態でクリックします。",
        ),
        "tip": "先頭の候補にいる場合は末尾の候補へ戻ります。",
        "help_query": "検索",
    },
    "pdf_search_next": {
        "title": "次の検索候補へ移動",
        "icon": "chevron_right",
        "shortcut": "Enter",
        "summary": "PDF内検索で見つかった1つ次の箇所へジャンプして強調表示します。",
        "steps": (
            "検索欄に文字を入力した状態でクリック（またはEnterキー）します。",
        ),
        "tip": "末尾の候補にいる場合は先頭の候補へ戻ります。",
        "help_query": "検索",
    },
    "pdf_search_list": {
        "title": "ページ別のヒット一覧",
        "icon": "list_ul",
        "shortcut": "",
        "summary": "検索語が見つかったページと件数を一覧表示し、目的のページへ直接ジャンプできます。",
        "steps": (
            "クリックして一覧から移動したいページを選びます。",
        ),
        "tip": "ヒット件数が0件のときは無効表示になります。",
        "help_query": "検索",
    },
    "pdf_search_highlight_all": {
        "title": "全箇所に蛍光マーカー",
        "icon": "highlighter",
        "shortcut": "",
        "summary": "検索に一致したPDF内のすべての箇所へ一括で蛍光マーカーを引きます。",
        "steps": (
            "検索結果が出ている状態でクリックすると全箇所へ一括反映されます。",
        ),
        "tip": "間違えた場合は Ctrl+Z で取り消すか、文字選択ツールで該当箇所を選んで「削除」できます。",
        "help_query": "マーカー",
    },
    "pdf_search_redact_all": {
        "title": "全箇所を一括目隠し",
        "icon": "eye_off",
        "shortcut": "",
        "summary": "検索に一致したPDF内のすべての箇所をモザイク・黒塗り・白塗りで一括目隠しします。",
        "steps": (
            "クリックしてモザイク／黒塗り／白塗りから方式を選ぶと一括適用されます。",
        ),
        "tip": "適用後に不要な箇所は Ctrl+Z または文字選択の「削除」で消せます。",
        "help_query": "目隠し",
    },
    "pdf_search_close": {
        "title": "PDF検索バーを閉じる",
        "icon": "tab_close",
        "shortcut": "Esc",
        "summary": "PDF内検索バーを閉じてハイライト表示を解除します。",
        "steps": (
            "クリックするか、検索欄で Esc キーを押します。",
        ),
        "tip": "再度検索したいときは Ctrl+F を押してください。",
        "help_query": "検索",
    },
    # --- PDF文字選択バー ---
    "pdf_sel_copy": {
        "title": "選択したPDF文字をコピー",
        "icon": "copy",
        "shortcut": "Ctrl + C",
        "summary": "選択中のPDFテキストをクリップボードへコピーします。",
        "steps": (
            "クリックすると他のアプリや入力欄へ Ctrl+V で貼り付けできます。",
        ),
        "tip": "ダブルクリックで単語、トリプルクリックで1行、Ctrl+Aでページ全文字を選べます。",
        "help_query": "文字選択",
    },
    "pdf_sel_marker": {
        "title": "選択文字へ蛍光マーカー",
        "icon": "highlighter",
        "shortcut": "",
        "summary": "選択中のPDF文字範囲に半透明の黄色い蛍光マーカーを引きます。",
        "steps": (
            "クリックすると即座にマーカーが付きます。",
        ),
        "tip": "消したいときは同じ箇所を再選択して「削除」ボタン（またはDeleteキー／Ctrl+Z）を押してください。",
        "help_query": "マーカー",
    },
    "pdf_sel_underline": {
        "title": "選択文字へ下線",
        "icon": "underline",
        "shortcut": "",
        "summary": "選択中のPDF文字範囲の下に現在の「線・枠の色」で下線を引きます。",
        "steps": (
            "クリックすると選択行の下に線が引かれます。",
        ),
        "tip": "消したいときは同じ箇所を再選択して「削除」ボタン（またはDeleteキー／Ctrl+Z）を押してください。",
        "help_query": "文字選択",
    },
    "pdf_sel_strike": {
        "title": "選択文字へ取り消し線",
        "icon": "strikethrough",
        "shortcut": "",
        "summary": "選択中のPDF文字範囲の中央に現在の「線・枠の色」で取り消し線を引きます。",
        "steps": (
            "クリックすると取り消し線が引かれます。",
        ),
        "tip": "消したいときは同じ箇所を再選択して「削除」ボタン（またはDeleteキー／Ctrl+Z）を押してください。",
        "help_query": "文字選択",
    },
    "pdf_sel_redact": {
        "title": "選択文字を目隠し",
        "icon": "eye_off",
        "shortcut": "",
        "summary": "選択中のPDF文字範囲をモザイク・黒塗り・白塗りで隠します。",
        "steps": (
            "クリックして表示されたメニューから隠す方式を選びます。",
        ),
        "tip": "元に戻したいときは同じ箇所を再選択して「削除」ボタン（またはDeleteキー／Ctrl+Z）を押してください。",
        "help_query": "目隠し",
    },
    "pdf_sel_delete": {
        "title": "選択範囲のPDF注釈を削除",
        "icon": "trash",
        "shortcut": "Delete",
        "summary": "選択中の文字範囲と重なっているマーカー・下線・取消線・目隠しをまとめて削除します。",
        "steps": (
            "注釈を消したい文字をドラッグ（またはダブル/トリプルクリック）して再選択し、クリックします。",
        ),
        "tip": "削除できるPDF注釈がない範囲ではグレー表示になります。誤って消しても Ctrl+Z で戻せます。",
        "help_query": "削除",
    },
    # --- 切り抜きフローティングバー ---
    "crop_confirm": {
        "title": "切り抜きを実行",
        "icon": "crop",
        "shortcut": "Enter",
        "summary": "選択した範囲だけを残して周囲を切り落とします。",
        "steps": (
            "枠の大きさや位置を確認し、クリック（または Enter／ダブルクリック）で確定します。",
        ),
        "tip": "切り抜き後も Ctrl+Z で元の画像サイズへ戻せます。",
        "help_query": "切り抜き",
    },
    "crop_cancel": {
        "title": "切り抜きをキャンセル",
        "icon": "tab_close",
        "shortcut": "Esc",
        "summary": "画像を切り抜かずに選択範囲を取り消します。",
        "steps": (
            "クリックするか Esc キーを押すと切り抜き範囲が解除されます。",
        ),
        "tip": "別ツールへ切り替えたり右クリックしたりしても選択モードへ戻れます。",
        "help_query": "切り抜き",
    },
    # --- サムネイル／注釈一覧パネル ---
    "thumb_close": {
        "title": "サムネイル一覧を隠す",
        "icon": "tab_close",
        "shortcut": "",
        "summary": "左側のページサムネイル一覧パネルを閉じて編集画面を広く表示します。",
        "steps": (
            "クリックすると閉じます。再表示は「移動方法 ▾」または「表示」メニューから行えます。",
        ),
        "tip": "各サムネイルを右クリックすると回転・複製・ページ挿入・削除ができます。",
        "help_query": "サムネイル",
    },
    "anno_refresh": {
        "title": "注釈一覧を更新",
        "icon": "rotate_cw",
        "shortcut": "",
        "summary": "現在のタブ全ページに書き込まれた注釈を再収集して一覧を最新状態にします。",
        "steps": (
            "クリックすると即座に最新の一覧へ更新されます。",
        ),
        "tip": "PDFマーカー・下線・取消線・目隠しも区別して表示されます。",
        "help_query": "注釈一覧",
    },
    "anno_close": {
        "title": "注釈一覧パネルを隠す",
        "icon": "tab_close",
        "shortcut": "Ctrl + Shift + L",
        "summary": "右側の注釈一覧パネルを閉じます。",
        "steps": (
            "クリックするか Ctrl+Shift+L を押すと開閉できます。",
        ),
        "tip": "指摘リストのコピーやCSV保存をしたいときにまた開けます。",
        "help_query": "注釈一覧",
    },
    "anno_copy": {
        "title": "注釈一覧をコピー",
        "icon": "copy",
        "shortcut": "",
        "summary": "一覧に表示されている全ページの指摘・コメントをテキスト形式でクリップボードへコピーします。",
        "steps": (
            "クリックしてコピーしたら、メールやチャットへ Ctrl+V でそのまま貼り付けできます。",
        ),
        "tip": "ページ番号・種別・内容がタブ区切りで出力されるため表計算ソフトにも貼り付けやすいです。",
        "help_query": "注釈一覧",
    },
    "anno_csv": {
        "title": "注釈一覧をCSV保存",
        "icon": "save_as",
        "shortcut": "",
        "summary": "注釈一覧をExcelで文字化けせず開けるCSV（UTF-8 BOM付き）ファイルとして保存します。",
        "steps": (
            "クリックして保存先とファイル名を選ぶと書き出されます。",
        ),
        "tip": "修正依頼やレビュー指摘の集計リスト作成に便利です。",
        "help_query": "注釈一覧",
    },
}

_HELP_HANDLERS = weakref.WeakKeyDictionary()


def build_toolbar_help_menu(
    parent,
    help_key,
    *,
    title_override="",
    extra_tip="",
    action_label="",
    action_enabled=True,
    action_slot=None,
    action_icon=None,
    extra_actions=None,
    on_open_help_center=None,
):
    """指定アイコンの使い方を表示するライトモード専用右クリックメニューを生成する"""
    info = TOOLBAR_HELP_DEFS.get(help_key)
    if not info:
        return None

    scale = get_ui_font_scale()
    menu = QMenu(parent)
    menu.setObjectName("toolbarHelpMenu")
    menu.setStyleSheet(
        scale_qss_fonts(
            "QMenu#toolbarHelpMenu { background-color: #FFFFFF; border: 1px solid #A9BCD2; "
            "border-radius: 6px; padding: 4px; }"
            "QMenu#toolbarHelpMenu::separator { height: 1px; background-color: #E1E7EE; margin: 4px 6px; }"
            "QMenu#toolbarHelpMenu::item { padding: 5px 12px; border-radius: 4px; color: #1B2430; font-size: 8.6pt; }"
            "QMenu#toolbarHelpMenu::item:selected { background-color: #E8F1FA; color: #005FB8; }"
            "QMenu#toolbarHelpMenu::item:disabled { color: #9AA5B1; background-color: transparent; }"
        )
    )

    card = QWidget(menu)
    card.setFixedWidth(round(316 * max(0.92, scale)))
    card.setStyleSheet("QWidget { background: transparent; }")
    vl = QVBoxLayout(card)
    vl.setContentsMargins(10, 8, 10, 6)
    vl.setSpacing(6)

    # ヘッダー（アイコン＋タイトル＋ショートカット）
    hl = QHBoxLayout()
    hl.setContentsMargins(0, 0, 0, 0)
    hl.setSpacing(7)

    ico_box_sz = max(20, round(20 * min(1.3, max(0.95, scale))))
    ico_px_sz = max(13, round(13 * min(1.3, max(0.95, scale))))
    ico_lbl = QLabel(card)
    ico_lbl.setFixedSize(ico_box_sz, ico_box_sz)
    ico_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    ico_lbl.setStyleSheet("background-color: #EAF3FC; border: 1px solid #C5DCF5; border-radius: 4px;")
    icon_name = info.get("icon", "info")
    ico_lbl.setPixmap(get_svg_icon(icon_name, color="#005FB8", size=ico_px_sz).pixmap(ico_px_sz, ico_px_sz))
    hl.addWidget(ico_lbl)

    title_text = title_override or info["title"]
    title_lbl = QLabel(title_text, card)
    title_lbl.setStyleSheet(f"border: none; color: #163B65; font-size: {scale_ui_pt(9.6):g}pt; font-weight: bold;")
    title_lbl.setWordWrap(True)
    hl.addWidget(title_lbl, 1)

    shortcut = info.get("shortcut", "")
    if shortcut:
        sc_lbl = QLabel(shortcut, card)
        sc_lbl.setStyleSheet(
            "background-color: #F0F4F8; border: 1px solid #CBD5E1; border-radius: 3px; "
            f"color: #334155; font-size: {scale_ui_pt(7.4):g}pt; font-weight: bold; padding: 1px 5px;"
        )
        hl.addWidget(sc_lbl)

    vl.addLayout(hl)

    # 概要
    summary_lbl = QLabel(info["summary"], card)
    summary_lbl.setWordWrap(True)
    summary_lbl.setStyleSheet(f"border: none; color: #1B2430; font-size: {scale_ui_pt(8.5):g}pt;")
    vl.addWidget(summary_lbl)

    # 使い方ステップ
    steps = info.get("steps") or ()
    if steps:
        steps_box = QFrame(card)
        steps_box.setStyleSheet(
            "QFrame { background-color: #F7F9FC; border: 1px solid #E2E8F0; border-radius: 4px; }"
        )
        sl = QVBoxLayout(steps_box)
        sl.setContentsMargins(8, 6, 8, 6)
        sl.setSpacing(3)

        sec_lbl = QLabel("使い方", steps_box)
        sec_lbl.setStyleSheet(
            f"border: none; background: transparent; color: #163B65; font-size: {scale_ui_pt(8.0):g}pt; font-weight: bold;"
        )
        sl.addWidget(sec_lbl)

        for idx, step_txt in enumerate(steps, start=1):
            st_lbl = QLabel(f"{idx}. {step_txt}", steps_box)
            st_lbl.setWordWrap(True)
            st_lbl.setStyleSheet(
                f"border: none; background: transparent; color: #2D3748; font-size: {scale_ui_pt(8.2):g}pt;"
            )
            sl.addWidget(st_lbl)
        vl.addWidget(steps_box)

    # 補足ポイント（＋現在選択中の種類ごとの補足）
    tip_lines = []
    if extra_tip:
        tip_lines.append(extra_tip)
    if info.get("tip"):
        tip_lines.append(f"ポイント: {info['tip']}")
    if tip_lines:
        tip_lbl = QLabel("\n".join(tip_lines), card)
        tip_lbl.setWordWrap(True)
        tip_lbl.setStyleSheet(
            "background-color: #EAF3FC; border: 1px solid #CFE3F7; border-radius: 4px; "
            f"color: #0E4278; font-size: {scale_ui_pt(8.0):g}pt; padding: 5px 7px;"
        )
        vl.addWidget(tip_lbl)

    card.adjustSize()
    wa = QWidgetAction(menu)
    wa.setDefaultWidget(card)
    menu.addAction(wa)

    if action_slot is not None or extra_actions or on_open_help_center is not None:
        menu.addSeparator()

    if action_slot is not None:
        lbl = action_label or f"「{title_text}」を使う"
        if not action_enabled:
            lbl = f"{lbl}（現在使用できません）"
        exec_act = QAction(lbl, menu)
        if action_icon is not None and not action_icon.isNull():
            exec_act.setIcon(action_icon)
        else:
            exec_act.setIcon(get_svg_icon(icon_name, color="#005FB8", size=14))
        exec_act.setEnabled(bool(action_enabled))
        exec_act.triggered.connect(lambda _c=False, fn=action_slot: QTimer.singleShot(0, fn))
        menu.addAction(exec_act)

    for ex_label, ex_icon_name, ex_slot in (extra_actions or ()):
        ea = QAction(ex_label, menu)
        if ex_icon_name:
            ea.setIcon(get_svg_icon(ex_icon_name, color="#163B65", size=14))
        ea.triggered.connect(lambda _c=False, fn=ex_slot: QTimer.singleShot(0, fn))
        menu.addAction(ea)

    if on_open_help_center is not None:
        q = info.get("help_query", "")
        help_act = QAction("ヘルプセンターで詳しく見る (F1)", menu)
        help_act.setIcon(get_svg_icon("book", color="#163B65", size=14))
        help_act.triggered.connect(lambda _c=False, query=q: QTimer.singleShot(0, lambda: on_open_help_center(query)))
        menu.addAction(help_act)

    return menu


def get_line_option_tip(line_type, label):
    note = _LINE_OPTION_TIPS.get(line_type, "")
    return f"現在の選択「{label}」: {note}" if note else ""


def get_shape_option_tip(shape_type, label):
    note = _SHAPE_OPTION_TIPS.get(shape_type, "")
    return f"現在の選択「{label}」: {note}" if note else ""


def get_fill_mode_tip(index, label):
    if 0 <= index < len(_FILL_MODE_TIPS):
        return f"現在の選択「{label}」: {_FILL_MODE_TIPS[index]}"
    return ""


def attach_toolbar_help(
    widget,
    help_key,
    main_win,
    *,
    title_fn=None,
    extra_tip_fn=None,
    action_label_fn=None,
    action_slot=None,
    enabled_fn=None,
    icon_fn=None,
    extra_actions=None,
):
    """ツールバー上のボタン・コンボ・ラベルへ右クリック使い方説明メニューを接続する"""
    if widget is None or help_key not in TOOLBAR_HELP_DEFS:
        return
    widget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

    def _show(local_pos):
        t_override = title_fn() if callable(title_fn) else ""
        ex_tip = extra_tip_fn() if callable(extra_tip_fn) else ""
        a_label = action_label_fn() if callable(action_label_fn) else ""
        is_en = bool(enabled_fn()) if enabled_fn is not None else widget.isEnabled()
        ico = icon_fn() if callable(icon_fn) else (widget.icon() if isinstance(widget, QToolButton) else None)
        on_help = (
            (lambda q: main_win.show_help_center(initial_tab=1, initial_query=q))
            if hasattr(main_win, "show_help_center")
            else None
        )
        menu = build_toolbar_help_menu(
            main_win,
            help_key,
            title_override=t_override,
            extra_tip=ex_tip,
            action_label=a_label,
            action_enabled=is_en,
            action_slot=action_slot,
            action_icon=ico,
            extra_actions=extra_actions,
            on_open_help_center=on_help,
        )
        if menu is None:
            return
        try:
            gpos = widget.mapToGlobal(QPoint(local_pos.x(), local_pos.y()))
            menu.exec(gpos)
        finally:
            menu.deleteLater()

    _HELP_HANDLERS[widget] = _show
    widget.customContextMenuRequested.connect(_show)


def install_container_help_proxy(container):
    """無効状態(disabled)の子ボタンへの右クリックを親コンテナから該当ボタンの説明メニューへ転送する"""
    if container is None:
        return
    container.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

    def _forward(local_pos):
        child = container.childAt(local_pos)
        while child is not None and child is not container:
            handler = _HELP_HANDLERS.get(child)
            if handler is not None:
                cpos = child.mapFrom(container, local_pos)
                handler(cpos)
                return
            child = child.parentWidget()

    container.customContextMenuRequested.connect(_forward)


def attach_lineedit_help_menu(line_edit, help_key, main_win, *, action_label_fn=None, action_slot=None):
    """編集可能なQLineEditの標準右クリックメニューを維持しつつ「使い方を見る」項目を追加する"""
    if line_edit is None or help_key not in TOOLBAR_HELP_DEFS:
        return
    line_edit.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

    def _show(local_pos):
        std_menu = line_edit.createStandardContextMenu()
        std_menu.addSeparator()
        help_act = QAction("この入力欄の使い方を見る...", std_menu)
        help_act.setIcon(get_svg_icon("info", color="#005FB8", size=14))

        def _open_help():
            on_help = (
                (lambda q: main_win.show_help_center(initial_tab=1, initial_query=q))
                if hasattr(main_win, "show_help_center")
                else None
            )
            hm = build_toolbar_help_menu(
                main_win,
                help_key,
                action_label=action_label_fn() if callable(action_label_fn) else "",
                action_enabled=line_edit.isEnabled(),
                action_slot=action_slot,
                on_open_help_center=on_help,
            )
            if hm is None:
                return
            try:
                hm.exec(line_edit.mapToGlobal(QPoint(local_pos.x(), local_pos.y())))
            finally:
                hm.deleteLater()

        help_act.triggered.connect(lambda _c=False: QTimer.singleShot(0, _open_help))
        std_menu.addAction(help_act)
        try:
            std_menu.exec(line_edit.mapToGlobal(QPoint(local_pos.x(), local_pos.y())))
        finally:
            std_menu.deleteLater()

    _HELP_HANDLERS[line_edit] = _show
    line_edit.customContextMenuRequested.connect(_show)
