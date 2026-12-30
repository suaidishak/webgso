"""Compatibility checks for the Envision ERS and MAS SOAP contracts."""
from types import SimpleNamespace
from xml.etree import ElementTree as ET

import pytest

from app import soap


@pytest.mark.parametrize(("url", "category", "service", "operation"), [
    (soap.ENVISION_ERS_WSDL, "mmf", soap.ENVISION_ERS_SOAP, "MMF"),
    (soap.ENVISION_ERS_SOAP, "dayahead", soap.ENVISION_ERS_SOAP, "DayAhead"),
    (soap.ENVISION_MAS_WSDL, "weekahead", soap.ENVISION_MAS_SOAP, "WeekAhead"),
    (soap.ENVISION_MAS_SOAP, "fourmonthsahead", soap.ENVISION_MAS_SOAP, "FourMonthsAhead"),
])
def test_envision_profile_uses_service_address_and_soap_body_auth(url, category, service, operation):
    profile = soap.profile(SimpleNamespace(url=url, category=category, protocol="rest"))
    assert profile == {"url": service, "operation": operation, "action": operation,
                       "version": "1.1", "namespace": soap.ENVISION_NAMESPACE}

    body = ET.fromstring(soap.envision_envelope(operation, "sample&user", "sample<password"))
    payload = body.find(f"{{{soap.NS_SOAP11}}}Body")[0]
    assert payload.tag == f"{{{soap.ENVISION_NAMESPACE}}}{operation}"
    assert [node.text for node in payload] == ["sample&user", "sample<password"]


@pytest.mark.parametrize(("url", "category"), [
    (soap.ENVISION_MAS_WSDL, "mmf"),
    (soap.ENVISION_ERS_WSDL, "rolling"),
    ("https://other.example/wsdl", "mmf"),
])
def test_no_automatic_provider_profile_for_unverified_operations(url, category):
    assert soap.profile(SimpleNamespace(url=url, category=category, protocol="rest")) is None


def _envelope(payload):
    return (f'<s:Envelope xmlns:s="{soap.NS_SOAP11}"><s:Body>{payload}'
            '</s:Body></s:Envelope>').encode()


def test_envision_mmf_normalises_parameter_names_times_and_station_values():
    xml = _envelope(f"""<MMFResponse xmlns="{soap.ENVISION_NAMESPACE}">
      <MMFResult><PlantDescription>BELS</PlantDescription><MMFArray><MMFParameter>
      <MeasurementTime>2026-12-07T10:00:00</MeasurementTime><ResultParameter>Humidity</ResultParameter>
      <Unit>%</Unit><MMF1>65.5</MMF1><MMF10>72</MMF10></MMFParameter></MMFArray></MMFResult>
    </MMFResponse>""")
    result = soap.convert(xml, "MMF", soap.ENVISION_NAMESPACE, "1.1")
    assert not result.flags
    assert result.body == {"MMFResponse": {"PlantName": "BELS", "MMFData": [{
        "Time": "2026-12-07T10:00:00", "Parameter": "Humidity", "Unit": "%", "MMF1": 65.5, "MMF10": 72,
    }]}}


def test_envision_forecast_reads_mw_instead_of_irradiance():
    xml = _envelope(f"""<DayAheadResponse xmlns="{soap.ENVISION_NAMESPACE}"><DayAheadResult>
      <ErrorCode>0</ErrorCode><PlantDescription>BELS</PlantDescription>
      <PlantForecastIntervals><PlantForecastIntervalNode>
      <IntervalStartTime>2026-12-07T10:00:00</IntervalStartTime><IntervalEndTime>2026-12-07T10:15:00</IntervalEndTime>
      <Forecast>
        <PlantForecastNode><ForecastValue>500</ForecastValue><ValueUnit>W/m2</ValueUnit></PlantForecastNode>
        <PlantForecastNode><DataErrorCode>0</DataErrorCode><ForecastValue>3.4</ForecastValue><ValueUnit>MW</ValueUnit></PlantForecastNode>
      </Forecast></PlantForecastIntervalNode></PlantForecastIntervals></DayAheadResult></DayAheadResponse>""")
    result = soap.convert(xml, "DayAhead", soap.ENVISION_NAMESPACE, "1.1")
    assert not result.flags
    assert result.body == {"ForecastResponse": {"PlantName": "BELS", "ForecastCategory": "DayAhead",
        "ForecastData": [{"StartTime": "2026-12-07T10:00:00", "EndTime": "2026-12-07T10:15:00",
                          "ForecastValue": 3.4, "Unit": "MW"}]}}
    paths = {p.get("path") for line in result.lines for p in line["parts"]}
    assert "/ForecastResponse/ForecastData/0/ForecastValue" in paths
