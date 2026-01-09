# GitHub Setup Guide

## Quick Setup

### 1. Initialize Git Repository (Already Done)

```bash
git init
```

### 2. Add All Files (Excluding Sensitive Data)

```bash
# Add all files (respects .gitignore)
git add .

# Verify what will be committed
git status
```

### 3. Create Initial Commit

```bash
git commit -m "Initial commit: Trading Signals Platform

- Complete ML pipeline for weekly stock signals
- PostgreSQL database integration
- Alpaca API trade execution
- Feedback system for learning from trades
- Model comparison and learning tools
- Comprehensive documentation"
```

### 4. Create GitHub Repository

1. Go to https://github.com/new
2. Repository name: `trading-signals-platform` (or your choice)
3. Description: "Python-based weekly stock signals system for US equities"
4. Choose: Public or Private
5. **DO NOT** initialize with README, .gitignore, or license (we already have these)
6. Click "Create repository"

### 5. Connect and Push

```bash
# Add remote (replace with your GitHub username and repo name)
git remote add origin https://github.com/YOUR_USERNAME/trading-signals-platform.git

# Rename main branch if needed
git branch -M main

# Push to GitHub
git push -u origin main
```

## What Gets Uploaded

### ✅ Included Files

- All Python source code (`app/` directory)
- Configuration files (`requirements.txt`, `tickers.txt`, `sector_map.csv`)
- Documentation (all `.md` files)
- Database schema (`app/schema.sql`, `app/migrations/`)
- Templates and scripts
- `.gitignore` and `.env.example`

### ❌ Excluded Files (via .gitignore)

- `.env` - Contains sensitive API keys and database credentials
- `artifacts/*.pkl` - Model files (too large)
- `artifacts/*.json` - Feature files
- `reports/*.html` and `reports/*.csv` - Generated reports
- `venv/` - Virtual environment
- `__pycache__/` - Python cache files
- `.DS_Store` - macOS system files
- `*.log` - Log files

## Security Checklist

Before pushing to GitHub:

- [x] ✅ `.env` file is in `.gitignore`
- [x] ✅ `.env.example` exists with placeholders
- [x] ✅ No API keys in code
- [x] ✅ No database passwords in code
- [x] ✅ No hardcoded credentials
- [x] ✅ Model artifacts excluded (too large)

## Repository Structure

```
trading-signals-platform/
├── .gitignore              # Excludes sensitive files
├── .env.example            # Template for environment variables
├── README.md               # Main documentation
├── requirements.txt        # Python dependencies
├── tickers.txt            # Stock universe
├── sector_map.csv         # Sector/industry mapping
├── execute_trades.py      # Trade execution script
├── app/                   # Main application code
│   ├── config.py
│   ├── db.py
│   ├── schema.sql
│   ├── clients/
│   ├── ingest_*.py
│   ├── train.py
│   ├── score_week.py
│   └── ...
├── AGENTS.md              # AI agent instructions
├── COMPREHENSIVE_TRADING_GUIDE.md
├── FEEDBACK_SYSTEM_GUIDE.md
├── MODEL_LEARNING_GUIDE.md
└── ... (other documentation)
```

## After Uploading

### For New Users

1. **Clone the repository:**
   ```bash
   git clone https://github.com/YOUR_USERNAME/trading-signals-platform.git
   cd trading-signals-platform
   ```

2. **Setup environment:**
   ```bash
   python -m venv venv
   source venv/bin/activate
   pip install -r requirements.txt
   cp .env.example .env
   # Edit .env with your credentials
   ```

3. **Initialize database:**
   ```bash
   psql $DATABASE_URL -f app/schema.sql
   psql $DATABASE_URL -f app/migrations/add_trade_feedback.sql
   ```

### For Updates

```bash
# Pull latest changes
git pull origin main

# If you have local changes
git stash
git pull origin main
git stash pop
```

## Continuous Updates

After making changes:

```bash
# Check what changed
git status

# Add changes
git add .

# Commit with descriptive message
git commit -m "Description of changes"

# Push to GitHub
git push origin main
```

## GitHub Features to Enable

1. **Issues**: Track bugs and feature requests
2. **Projects**: Organize tasks and milestones
3. **Actions**: Set up CI/CD (optional)
4. **Wiki**: Additional documentation (optional)
5. **Releases**: Tag versions (e.g., v1.0.0)

## License

Consider adding a LICENSE file. Common choices:
- MIT License (permissive)
- Apache 2.0 (permissive with patent protection)
- GPL v3 (copyleft)

## Summary

✅ **Ready to upload!** All sensitive files are excluded via `.gitignore`.

**Next steps:**
1. Review `git status` to verify what will be committed
2. Create GitHub repository
3. Push code
4. Share with collaborators (if public)

**Remember:** Never commit `.env` file or any files with API keys or passwords!
