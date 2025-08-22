# backend/main.py
from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
import fitz  # PyMuPDF
import docx
import openai
import os
import tempfile
import re
import logging
from typing import Optional, Dict, Any
import json

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

openai.api_key = os.getenv("OPENAI_API_KEY")

app = FastAPI(title="Resume Parser API", version="2.0.0")

# Allow requests from Supabase and frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",  # Frontend dev
        "https://localhost:5173",  # Frontend dev HTTPS
        "https://*.supabase.co",   # Supabase functions
        "https://*.supabase.com",  # Supabase dashboard
        "*"  # Allow all origins for now (you can restrict this later)
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

def extract_text_from_pdf(path: str) -> str:
    """Enhanced PDF text extraction with better formatting preservation"""
    try:
        doc = fitz.open(path)
        text_parts = []
        
        for page_num in range(len(doc)):
            page = doc.load_page(page_num)
            
            # Extract text with better formatting
            text = page.get_text("text")
            
            # Clean up common PDF artifacts
            text = re.sub(r'\f', '\n', text)  # Form feed to newline
            text = re.sub(r'[^\x00-\x7F]+', ' ', text)  # Remove non-ASCII chars
            text = re.sub(r'\s+', ' ', text)  # Normalize whitespace
            
            text_parts.append(text.strip())
        
        doc.close()
        return '\n\n'.join(text_parts)
    except Exception as e:
        logger.error(f"PDF extraction error: {e}")
        raise HTTPException(status_code=400, detail=f"PDF extraction failed: {str(e)}")

def extract_text_from_docx(path: str) -> str:
    """Enhanced DOCX text extraction with better structure preservation"""
    try:
        doc = docx.Document(path)
        text_parts = []
        
        # Extract paragraphs
        for para in doc.paragraphs:
            if para.text.strip():
                text_parts.append(para.text.strip())
        
        # Extract tables
        for table in doc.tables:
            for row in table.rows:
                row_text = []
                for cell in row.cells:
                    if cell.text.strip():
                        row_text.append(cell.text.strip())
                if row_text:
                    text_parts.append(' | '.join(row_text))
        
        return '\n\n'.join(text_parts)
    except Exception as e:
        logger.error(f"DOCX extraction error: {e}")
        raise HTTPException(status_code=400, detail=f"DOCX extraction failed: {str(e)}")

def clean_extracted_text(text: str) -> str:
    """Enhanced text cleaning with better formatting"""
    if not text:
        return ""
    
    # Remove multiple spaces and tabs
    text = re.sub(r"[ \t]+", " ", text)
    
    # Remove multiple newlines but preserve paragraph breaks
    text = re.sub(r"\n{3,}", "\n\n", text)
    
    # Remove common PDF artifacts
    text = re.sub(r'[^\x00-\x7F]+', ' ', text)  # Remove non-ASCII chars
    text = re.sub(r'[^\w\s\-\.\,\:\;\@\+\#\(\)\[\]\{\}\=\&\|\!\?]', ' ', text)  # Keep only useful punctuation
    
    # Clean up bullet points and lists
    text = re.sub(r'^\s*[•\-\*]\s*', '• ', text, flags=re.MULTILINE)
    
    # Strip leading/trailing spaces
    text = text.strip()
    
    return text

def validate_file_size(file_size: int, max_size_mb: int = 10) -> bool:
    """Validate file size"""
    max_size_bytes = max_size_mb * 1024 * 1024
    return file_size <= max_size_bytes

def validate_file_type(filename: str) -> bool:
    """Validate file type"""
    allowed_extensions = {'.pdf', '.doc', '.docx'}
    file_ext = os.path.splitext(filename.lower())[1]
    return file_ext in allowed_extensions

@app.get("/")
async def root():
    return {"message": "Resume Parser API is running", "version": "2.0.0"}

@app.get("/health")
async def health_check():
    return {"status": "healthy", "service": "resume-parser-api", "version": "2.0.0"}

@app.post("/parse-resume")
async def parse_resume(file: UploadFile = File(...)):
    """Enhanced resume parsing endpoint with better error handling and validation"""
    try:
        # Validate file
        if not file.filename:
            raise HTTPException(status_code=400, detail="No filename provided")
        
        if not validate_file_type(file.filename):
            raise HTTPException(
                status_code=400, 
                detail=f"Unsupported file type. Allowed: PDF, DOC, DOCX"
            )
        
        # Read file content
        content = await file.read()
        if not validate_file_size(len(content)):
            raise HTTPException(
                status_code=400, 
                detail="File too large. Maximum size: 10MB"
            )
        
        # Extract file extension
        ext = file.filename.split(".")[-1].lower()
        
        # Create temporary file
        with tempfile.NamedTemporaryFile(delete=False, suffix=f".{ext}") as temp:
            temp.write(content)
            temp.flush()
            path = temp.name
        
        try:
            # Extract text based on file type
            if ext == "pdf":
                text = extract_text_from_pdf(path)
            elif ext in ["doc", "docx"]:
                text = extract_text_from_docx(path)
            else:
                raise HTTPException(status_code=400, detail="Unsupported file format")
            
            # Clean the extracted text
            cleaned_text = clean_extracted_text(text)
            
            # Validate extracted text
            if not cleaned_text or len(cleaned_text.strip()) < 50:
                raise HTTPException(
                    status_code=400, 
                    detail="Insufficient text extracted. Please ensure the file contains readable text."
                )
            
            logger.info(f"Successfully extracted {len(cleaned_text)} characters from {file.filename}")
            
            return {
                "text": cleaned_text, 
                "success": True,
                "file_info": {
                    "filename": file.filename,
                    "size_bytes": len(content),
                    "extracted_length": len(cleaned_text)
                }
            }
            
        finally:
            # Clean up temporary file
            if os.path.exists(path):
                os.remove(path)
                
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Unexpected error processing {file.filename}: {e}")
        raise HTTPException(status_code=500, detail=f"Processing failed: {str(e)}")

