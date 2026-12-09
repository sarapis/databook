"""The NYCDB housing datasets a building profile shows (map convergence Phase 2).

Ported from the map's `src/lib/buildingDatasets.ts` (sarapis/map_databook) so
Databook's /building pages show the same tables with the same columns; one owner
here from now on. `COLUMNS` keys are matched against api2's rows CASE-INSENSITIVELY
(NYCDB tables vary in casing), and a key that matches nothing renders "-", so a
test pins every table's columns against a recorded api2 row.
"""

# table -> (display name, agency, NYC Open Data 4x4 id)
SOURCES = {
    "hpd_violations": ("HPD Violations", "HPD", "wvxf-dwi5"),
    "hpd_complaints": ("HPD Complaints", "HPD", "uwyv-629c"),
    "housing_litigations": ("HPD Litigations", "HPD", "59kj-x8nc"),
    "hpd_registrations": ("HPD Registrations", "HPD", "tesw-yqqr"),
    "hpd_charges": ("HPD Charges", "HPD", "784x-bfwx"),
    "hpd_vacate_orders": ("Vacate Orders", "HPD", "mdz6-bv3a"),
    "hpd_aep": ("Alt. Enforcement", "HPD", "hcir-3275"),
    "hpd_conh": ("No Harassment Cert", "HPD", "bzxi-2tsw"),
    "hpd_affordable_building": ("Affordable Housing", "HPD", "hg8x-zxpr"),
    "hpd_underlying_conditions": ("Underlying Conditions", "HPD", "pmmk-sd78"),
    "dob_violations": ("DOB Violations", "DOB", "3h2n-5cm9"),
    "dob_complaints": ("DOB Complaints", "DOB", "eabe-havv"),
    "dob_job_filings": ("Job Filings", "DOB", "ic3t-wcy2"),
    "dob_certificate_of_occupancy": ("Cert of Occupancy", "DOB", "bs8b-p36w"),
    "ecb_violations": ("ECB Violations", "DOB", "6bgk-3dad"),
    "dof_sales": ("Sales", "DOF", "usep-8jbt"),
    "dof_annualized_sales": ("Annualized Sales", "DOF", "w2pb-icbu"),
    "dof_exemptions": ("Tax Exemptions", "DOF", "sqmu-2ixd"),
    "dof_tax_lien": ("Tax Lien", "DOF", "9rz4-mjek"),
    "j51_exemptions": ("J-51 Exemptions", "DOF", "bwge-ux6n"),
    "acris_real_property_master": ("ACRIS Records", "DOF", "bnx9-e6tj"),
    "acris_real_property_legals": ("ACRIS Legals", "DOF", "8h5j-fqxa"),
    "acris_real_property_parties": ("ACRIS Parties", "DOF", "636b-3b5g"),
    "evictions": ("Evictions", "DOI", "6z8x-wfk4"),
    "oath_hearings": ("OATH Hearings", "OATH", "jz4z-kudi"),
    "dohmh_rodent_inspections": ("Rodent Inspections", "DOHMH", "p937-wjvj"),
    "dcp_housing_db": ("Housing Database", "DCP", "hg8x-zxpr"),
    "dhs_daily_report": ("DHS Daily Report", "DHS", "3z5c-h5r5"),
    "nycha_developments": ("NYCHA Developments", "NYCHA", "evjd-dqpz"),
}

# Display order: HPD, DOB, DOF/ACRIS, then the rest (the map's order).
TABLES = [
    "hpd_violations", "hpd_complaints", "housing_litigations", "hpd_registrations", "hpd_charges",
    "hpd_vacate_orders", "hpd_aep", "hpd_conh", "hpd_affordable_building", "hpd_underlying_conditions",
    "dob_violations", "dob_complaints", "dob_job_filings", "ecb_violations", "dob_certificate_of_occupancy",
    "dof_sales", "dof_annualized_sales", "acris_real_property_master", "acris_real_property_legals", "acris_real_property_parties",
    "dof_exemptions", "dof_tax_lien", "j51_exemptions", "evictions", "oath_hearings",
    "dohmh_rodent_inspections", "dcp_housing_db", "dhs_daily_report", "nycha_developments",
]

# table -> [(api2 column, label, format)]; format is money|number|date|id|None.
COLUMNS = {
    "hpd_violations": [("InspectionDate", "Date", 'date'), ("Class", "Class", None), ("CurrentStatus", "Status", None), ("NOVDescription", "Description", None)],
    "hpd_complaints": [("Received Date", "Date", 'date'), ("Major Category", "Type", None), ("Complaint Status", "Status", None)],
    "housing_litigations": [("CaseOpenDate", "Date", 'date'), ("CaseType", "Type", None), ("CaseStatus", "Status", None), ("Respondent", "Respondent", None)],
    "hpd_registrations": [("RegistrationID", "Reg ID", 'id'), ("NumberOfFloors", "Floors", 'number'), ("NumberOfApartments", "Units", 'number')],
    "hpd_charges": [("InvoiceDate", "Date", 'date'), ("OMONumber", "OMO #", 'id'), ("InvoiceBillAmount", "Billed", 'money'), ("InvoiceStatus", "Status", None)],
    "hpd_vacate_orders": [("VACATE EFFECTIVE DATE", "Date", 'date'), ("VACATE TYPE", "Type", None), ("PRIMARY VACATE REASON", "Reason", None), ("NUMBER OF VACATED UNITS", "Units", 'number')],
    "hpd_aep": [("AEP_ROUND", "Round", None), ("CURRENT_STATUS", "Status", None), ("AEP_START_DATE", "Start", 'date'), ("DISCHARGE_DATE", "Discharged", 'date')],
    "hpd_conh": [("Date Added", "Date", 'date'), ("Harassment Finding", "Harassment", None), ("Street Address", "Address", None)],
    "hpd_affordable_building": [("Project Name", "Project", None), ("All Counted Units", "Units", 'number'), ("Project Completion Date", "Completed", 'date'), ("Reporting Construction Type", "Type", None)],
    "hpd_underlying_conditions": [("CURRENT_STATUS", "Status", None), ("ORDER_ISSUE_DATE", "Order Date", 'date'), ("TOTAL_UNITS", "Units", 'number')],
    "dob_violations": [("ISSUE_DATE", "Date", 'date'), ("VIOLATION_TYPE", "Type", None), ("VIOLATION_CATEGORY", "Category", None), ("DESCRIPTION", "Description", None)],
    "dob_complaints": [("Date Entered", "Date", 'date'), ("Complaint Category", "Category", None), ("Status", "Status", None)],
    "dob_job_filings": [("Latest Action Date", "Date", 'date'), ("Job Type", "Type", None), ("Job Status Descrp", "Status", None), ("Job Description", "Description", None)],
    "ecb_violations": [("ISSUE_DATE", "Date", 'date'), ("VIOLATION_TYPE", "Type", None), ("ECB_VIOLATION_STATUS", "Status", None), ("BALANCE_DUE", "Balance Due", 'money')],
    "dob_certificate_of_occupancy": [("C_O_ISSUE_DATE", "Date", 'date'), ("ISSUE_TYPE", "Issue Type", None), ("JOB_TYPE", "Job Type", None), ("APPLICATION_STATUS_RAW", "Status", None)],
    "dof_sales": [("SALE DATE", "Date", 'date'), ("SALE PRICE", "Price", 'money'), ("BUILDING CLASS AT TIME OF SALE", "Class", None)],
    "dof_annualized_sales": [("SALE DATE", "Date", 'date'), ("SALE PRICE", "Price", 'money'), ("BUILDING CLASS AT TIME OF SALE", "Class", None)],
    "acris_real_property_master": [("DOC_DATE", "Date", 'date'), ("DOC_TYPE", "Type", None), ("DOC_AMOUNT", "Amount", 'money'), ("RECORDED_FILED", "Filed", 'date')],
    "acris_real_property_legals": [("DOCUMENT ID", "Document ID", 'id'), ("PROPERTY TYPE", "Property Type", None), ("BOROUGH", "Boro", None), ("GOOD THROUGH DATE", "Good Through", 'date')],
    "acris_real_property_parties": [("DOC_DATE", "Date", 'date'), ("DOC_TYPE", "Type", None), ("NAME", "Party", None), ("PARTY_TYPE", "Role", None)],
    "dof_exemptions": [("EXEMPT_CODE", "Code", 'id'), ("EXEMPT_DESCRIPTION", "Description", None), ("EXEMPT_AMOUNT", "Amount", 'money')],
    "dof_tax_lien": [("Month", "Month", None), ("Cycle", "Cycle", None), ("Tax Class Code", "Tax Class", None), ("Building Class", "Building Class", None), ("Water Debt Only", "Water Debt Only", None)],
    "j51_exemptions": [("TAX_YEAR", "Tax Year", None), ("EXEMPT_AMT", "Exemption", 'money'), ("ABATEMENT", "Abatement", 'money'), ("AMT_REMAIN", "Remaining", 'money')],
    "evictions": [("Executed Date", "Date", 'date'), ("Eviction Address", "Address", None), ("Residential/Commercial", "Type", None), ("Marshal Last Name", "Marshal", None)],
    "oath_hearings": [("HEARING_DATE_TIME", "Date", 'date'), ("VIOLATION_TYPE", "Type", None), ("PENALTY_BALANCE_DUE", "Penalty", 'money'), ("HEARING_STATUS", "Status", None)],
    "dohmh_rodent_inspections": [("INSPECTION_DATE", "Date", 'date'), ("INSPECTION_TYPE", "Type", None), ("RESULT", "Result", None)],
    "dcp_housing_db": [("Job_Type", "Type", None), ("Job_Status", "Status", None), ("DateComplt", "Completed", 'date'), ("ClassANet", "Net Units", 'number')],
    "dhs_daily_report": [("REPORT_DATE", "Date", 'date'), ("TOTAL_INDIVIDUALS", "Individuals", 'number'), ("TOTAL_CHILDREN", "Children", 'number')],
    "nycha_developments": [("DEVELOPMENT", "Development", None), ("TOTAL_NUMBER_OF_APARTMENTS", "Apartments", 'number'), ("BOROUGH", "Borough", None)],
}

LAND_USE = {
    "01": "One & two family", "02": "Multi-family walk-up", "03": "Multi-family elevator",
    "04": "Mixed residential & commercial", "05": "Commercial & office",
    "06": "Industrial & manufacturing", "07": "Transportation & utility",
    "08": "Public facilities & institutions", "09": "Open space & outdoor recreation",
    "10": "Parking facilities", "11": "Vacant land",
}

OWNER_TYPE = {"C": "City", "M": "Mixed", "P": "Private", "X": "Tax exempt", "O": "Other public"}


def pick(row: dict, key: str):
    """A column's value, matched exactly, else case-insensitively, else None."""
    if key in row:
        return row[key]
    low = key.lower()
    for k, v in row.items():
        if k.lower() == low:
            return v
    return None
