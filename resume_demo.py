from resume_parser import parse_resume, extract_pdf_text

resume=extract_pdf_text("Anonymized_Resume.pdf")

profile=parse_resume(resume)

print(profile.model_dump_json(indent=4))