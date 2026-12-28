# geo-pdf2epub

[![CI](https://github.com/khimsh/geo-pdf2epub/actions/workflows/ci.yml/badge.svg)](https://github.com/khimsh/geo-pdf2epub/actions/workflows/ci.yml)

ქართული PDF წიგნების გადაყვანა EPUB ფორმატში, ელწიგნების
წამკითხველებისთვის (Kindle, Kobo, PocketBook, Apple Books, ტელეფონი).

პროგრამა სტრიქონებს აბზაცებად აერთებს, გადატანილ სიტყვებს აწებებს, შლის
გვერდის ნომრებსა და კოლონტიტულებს, ქმნის სარჩევს, სქოლიოებსა და გარეკანს.
ძველ ქართულ შრიფტებსაც (Kolkheti, AcadNusx, LitNusx, DumbaNusx და სხვა) კითხულობს.

> **სკანირებული PDF არ გამოდგება.** თუ PDF-ში ტექსტის მონიშვნა და კოპირება
> შეგიძლიათ, იმუშავებს.

## დაყენება

ერთხელ საჭიროა. ბრძანებები ტერმინალში უნდა ჩასვათ: დააკოპირეთ, ჩასვით და
დააჭირეთ Enter-ს.

**1. გახსენით ტერმინალი**

- **Mac:** `⌘ Command` + `Space`, აკრიფეთ `Terminal`, Enter.
- **Windows:** Start, აკრიფეთ `PowerShell`, გახსენით **Windows PowerShell**.

**2. დააყენეთ uv** (ის დანარჩენს თავად ჩამოტვირთავს)

Mac:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Windows:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

შემდეგ **დახურეთ ტერმინალი და თავიდან გახსენით.**

**3. დააყენეთ geo-pdf2epub** (ერთ სტრიქონად დააკოპირეთ)

```bash
uv tool install https://github.com/khimsh/geo-pdf2epub/archive/refs/heads/main.zip -c https://raw.githubusercontent.com/khimsh/geo-pdf2epub/main/constraints.txt
```

ბოლოს დაიწერება `Installed 1 executable: geo-pdf2epub`.

## წიგნის გადაყვანა

1. ფაილს დაარქვით `ავტორი - სათაური.pdf`, მაგალითად `ოსკარ უაილდი - სალომე.pdf`.
2. ტერმინალში აკრიფეთ `geo-pdf2epub convert --review` და ბოლოში **ერთი ჰარი**.
3. PDF მაუსით გადაათრიეთ ტერმინალში და დააჭირეთ Enter-ს.

PDF-ის გვერდით გაჩნდება EPUB და `.review.html`. ეს უკანასკნელი ბრაუზერში
გახსენით: იქ ჩანს ადგილები, სადაც პროგრამა დარწმუნებული არ იყო, PDF-ისა და
EPUB-ის ტექსტი გვერდიგვერდ.

**ბევრი წიგნი ერთად:** ფაილის ნაცვლად მთელი საქაღალდე გადაათრიეთ.

## როცა რაღაც არ გამოდის

| რას ხედავთ | რა ვქნათ |
|---|---|
| `command not found` ან `is not recognized` | ტერმინალი თავიდან გახსენით. თუ არ უშველა: `uv tool update-shell` და ისევ თავიდან გახსენით |
| `the PDF has (almost) no text` | PDF სკანირებულია, ჯერ ტექსტის ამოცნობა (OCR) სჭირდება |
| `the PDF is password-protected` | ჯერ პაროლი მოხსენით |
| `have no Unicode mapping` | PDF-ში ზოგი ასო დაზიანებულია (`�`). ჩამოთვლილ გვერდებზე ხელით გასწორება სჭირდება |
| არასწორი სათაური ან ავტორი | შეამოწმეთ ფაილის სახელი, ან დაამატეთ `--title "…"` / `--author "…"` |
| გარეკანად სხვა გვერდი გამოჩნდა | დაამატეთ `--cover-page 2` (ან სწორი გვერდის ნომერი) |

სხვა პარამეტრები: [docs/options.md](docs/options.md).

თუ წიგნი ცუდად გადავიდა, [დაწერეთ აქ](https://github.com/khimsh/geo-pdf2epub/issues):
რა წიგნია და რომელ გვერდზეა პრობლემა. PDF-ს ნუ ატვირთავთ, იქ ყველაფერი
ყველასთვის ჩანს.

## განახლება და წაშლა

განახლება: დაყენების მე-3 ბრძანება, `install`-ის შემდეგ `--reinstall`-ით:

```bash
uv tool install --reinstall https://github.com/khimsh/geo-pdf2epub/archive/refs/heads/main.zip -c https://raw.githubusercontent.com/khimsh/geo-pdf2epub/main/constraints.txt
```

წაშლა: `uv tool uninstall geo-pdf2epub`.

პროგრამა მხოლოდ თქვენს კომპიუტერზე მუშაობს და წიგნებს არსად აგზავნის.

---

დეველოპერებისთვის: [CONTRIBUTING.md](CONTRIBUTING.md).
