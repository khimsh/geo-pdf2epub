# geo-pdf2epub: დეველოპერებისთვის

```bash
git clone https://github.com/khimsh/geo-pdf2epub.git
cd geo-pdf2epub
uv sync
uv run pytest     # ტესტები
uv run mypy       # ტიპების შემოწმება
```

- ტესტებს ქართული შრიფტი სჭირდება (macOS-ზე ჩაშენებულია, Debian/Ubuntu-ზე:
  `apt install fonts-noto-core fonts-dejavu-core`).
- თუ `epubcheck` დაყენებულია (`brew install epubcheck`), ტესტები შედეგის
  ვალიდურობასაც ამოწმებს.
- სამუშაო `dev` ბრანჩზე მიდის. `main`-ში მხოლოდ გამოშვებული ვერსიებია
  (მომხმარებლები იქიდან აყენებენ): ცვლილება იქ მხოლოდ `dev`-დან pull
  request-ით შედის, როცა ტესტები გაივლის. მანამდე `pyproject.toml`-ში
  `version` გაზარდეთ; შერწყმის შემდეგ `vX.Y.Z` ტეგი და GitHub-ის
  release თავისით იქმნება (`.github/workflows/release.yml`).
- GitHub-ზე ყოველი push-ისა და pull request-ის დროს (და ყოველ კვირას)
  ავტომატურად ეშვება ტესტები, ტიპების შემოწმება და დამოკიდებულებების
  ცნობილი ხარვეზების შემოწმება (`uv audit`), შრიფტითა და EPUBCheck-ით
  (`.github/workflows/ci.yml`).
- `uv.lock`-ის შეცვლის შემდეგ (მაგ. `uv lock --upgrade`) `constraints.txt`
  განაახლეთ, თორემ CI ჩავარდება:
  `uv export --locked --no-dev --no-emit-project --no-hashes -o constraints.txt`.
- GitHub Actions კონკრეტულ commit-ებზეა მიბმული; განახლებებს Dependabot
  `dev`-ში სთავაზობს.
- PDF, EPUB ფაილები და `samples/` საქაღალდე git-ში არ ინახება. საავტორო
  უფლებით დაცული წიგნები რეპოზიტორიაში არ დაამატოთ.
- კოდის შეცვლის შემდეგ `samples/`-ში არსებული წიგნები გადაამოწმეთ:
  `uv run python scripts/check_samples.py`. სკრიპტი ყველა წიგნს გადაიყვანს და
  შედეგს წინა ჯერს შეადარებს (აბზაცები, სქოლიოები, თავები, მეტამონაცემები,
  EPUBCheck, სრული ტექსტი). თუ ცვლილება სასურველია, დაადასტურეთ `--update`-ით.
- სიტყვები, რომელთა შესახებაც წიგნი თავად ვერაფერს ამბობს,
  `src/geo_pdf2epub/compounds.txt`-შია: დეფისიანი რთული სიტყვები (`დღე-ღამე`,
  `ჭკუა-გონება`) და ერთად დაწერილი, გაორმაგებულის მსგავსი სიტყვები
  (`ბულბული`, `ლაქლაქი`). ახალი სიტყვის დამატების წესი ფაილის თავშია.
- სწრაფი დიაგნოსტიკა: `geo-pdf2epub lines წიგნი.pdf -p 12` აჩვენებს მე-12
  გვერდის სტრიქონებს, მათ მდებარეობასა და შრიფტის ზომას.

ეტაპები: `extract` → `clean` → `metadata` → `footnotes` → `images` →
`paragraphs` → `chapters` → `epub`. თითოეული ცალკე მოდულია `src/geo_pdf2epub/`-ში.
