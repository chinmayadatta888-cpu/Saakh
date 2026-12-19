# Saakh

Saakh is a Tamil-first voice helper for small business owners. The prototype turns spoken business notes into facts and uses recorded numbers to make a simple, spoken insight.

The pieces are currently tested separately. The complete web application is still planned.

## Windows setup

Use an approved Python installation, version 3.10 or newer. Create a virtual environment named `venv` in the project folder and install the packages listed in `requirements.txt` through your approved setup process.

Open PowerShell in the project folder and run the local tests.

```powershell
Set-Location D:\saakh
.\venv\Scripts\python.exe -m unittest discover -s tests -q
```

## What is simulated

- The demo founder and four weeks of business records are made up.
- Most automated tests use made-up records and simulated service responses.
- The call simulator is planned to imitate a phone call in the browser.
- Mock corroboration is planned to demonstrate a second source confirming a record.
- Local test boards and their saved example runs are outside the application source.
- The complete browser and phone experience is still planned.
