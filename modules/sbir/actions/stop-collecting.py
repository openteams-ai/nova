def run(input):
    if input["record"]["fields"]["fetch_error"]:
        return {"output": {"summary": "Nothing more is asked of SBIR.gov for this batch."}}
    said = ("Nova did not finish reading SBIR.gov within 3 days, so it has stopped asking. On SBIR.gov's topic search "
            "(www.sbir.gov/topics), with the status set to open, choose Download. Attach the file to this batch (The month's export, "
            "on its Details tab), then choose Load the export.")
    return {"set": {"fetch_error": said}, "output": {"summary": "Stopped asking SBIR.gov: the batch waits for an export."}}
