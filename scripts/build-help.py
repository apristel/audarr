from pathlib import Path
import json
root=Path(__file__).resolve().parent.parent
skip={'google-oauth-review.md'}
rows=[]
for p in sorted((root/'docs').glob('*.md')):
 if p.name in skip:continue
 raw=p.read_text(encoding='utf-8-sig');title=next((s[2:].strip() for s in raw.splitlines() if s.startswith('# ')),p.stem)
 rows.append({'id':p.stem,'title':title,'text':raw})
(root/'web/help-docs.js').write_text("'use strict';\nconst HELP_DOCS="+json.dumps(rows,ensure_ascii=False,separators=(',',':'))+';\n',encoding='utf-8')
