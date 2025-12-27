# ReceiptFlow - Smart Receipt Parser Frontend

A modern React + TypeScript frontend for the ReceiptFlow Smart Receipt Parser POC.

## Tech Stack

- **Vite** - Build tool and dev server
- **React 18** - UI framework
- **TypeScript** - Type safety
- **Tailwind CSS** - Styling
- **React Router** - Client-side routing

## Getting Started

### Prerequisites

- Node.js 18+ and npm

### Installation

1. Install dependencies:

```bash
npm install
```

2. Create a `.env` file in the root directory:

```env
VITE_API_BASE_URL=http://localhost:8000
```

3. Start the development server:

```bash
npm run dev
```

The app will be available at `http://localhost:5173` (or the next available port).

### Build for Production

```bash
npm run build
```

The built files will be in the `dist/` directory.

## Project Structure

```
src/
├── api/
│   └── client.ts          # API client with fetch helpers
├── components/
│   ├── Layout.tsx         # Main layout with navbar
│   ├── PhoneGate.tsx      # Phone number entry modal
│   ├── UsageBadge.tsx     # Usage counter badge
│   ├── UploadArea.tsx     # Drag & drop upload component
│   └── ReceiptCard.tsx    # Receipt display card
├── pages/
│   ├── UploadPage.tsx     # Upload & parse page
│   └── ReceiptsPage.tsx   # Receipt history with filters
├── types/
│   └── receipt.ts         # TypeScript interfaces
├── App.tsx                # Main app with routing
└── main.tsx               # Entry point
```

## Features

- **Phone-based Identity**: Simple phone number entry (stored in localStorage, no OTP)
- **Receipt Upload**: Drag & drop or click to upload receipt images
- **Receipt Parsing**: Automatic extraction of merchant, date, totals, categories, and line items
- **Receipt History**: View all receipts with filtering by merchant, category, and date range
- **Usage Tracking**: Display current plan and free receipt usage limits
- **Error Handling**: Graceful handling of API errors and limit reached scenarios

## API Integration

The frontend expects a FastAPI backend with these endpoints:

- `GET /health` - Health check
- `GET /api/usage` - Get usage information
- `GET /api/receipts` - Get user's receipts
- `POST /api/receipts/parse` - Upload and parse receipts (multipart/form-data with `files` field)

All endpoints expect the `X-User-Phone` header for user identification.

## Environment Variables

- `VITE_API_BASE_URL` - Base URL for the backend API (default: `http://localhost:8000`)

