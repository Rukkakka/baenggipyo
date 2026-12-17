from pydantic import (
    Field,
    RootModel,
)

from baenggipyo.core.schema import ResponseModel

from typing import Annotated


class SkyscannerDistanceModel(ResponseModel):
    """근처 공항까지의 거리."""

    value: Annotated[
        float | None,
        Field(description='거리 값', alias='Value')
    ] = None
    unit_code: Annotated[
        str | None,
        Field(description='거리 단위 (kilometre)', alias='UnitCode')
    ] = None


class SkyscannerAutosuggestPlaceModel(ResponseModel):
    """자동완성 후보 하나. `PlaceId == CityId` 면 도시, 아니면 공항이다 (나라는 `PlaceId == CountryId`).

    `CityId` 가 빈 도시 후보가 있다 (오사카 OSAA·부쿠레슈티 BUCH). 도시는 자기 엔티티가 곧 컨테이너라 `GeoId == GeoContainerId` 다.
    '부산' 의 PUSA 는 도시가 아니라 `GENERAL_SEARCH_V2` 근처 공항 항목이었다 (2026-11-27 실측). 그 항목의 실제 후보는 `AirportInformation` 에 있다.
    """

    place_id: Annotated[
        str | None,
        Field(description="스카이 ID (공항 NRT, 도시 TYOA, 나라 JP). 근처 공항 항목 바깥에는 없을 수 있다 (2026-12-15 'CIA' 의 Ciater·Cía 항목)", alias='PlaceId')
    ] = None
    place_name: Annotated[
        str | None,
        Field(description='이름 (공항은 "도쿄 나리타" 처럼 도시 이름이 붙는다)', alias='PlaceName')
    ] = None
    iata_code: Annotated[
        str | None,
        Field(description='도시 IATA 코드 (도시만 채워진다)', alias='IataCode')
    ] = None
    city_id: Annotated[
        str | None,
        Field(description='도시 스카이 ID', alias='CityId')
    ] = None
    city_name: Annotated[
        str | None,
        Field(description='도시 이름', alias='CityName')
    ] = None
    country_id: Annotated[
        str | None,
        Field(description='나라 코드', alias='CountryId')
    ] = None
    country_name: Annotated[
        str | None,
        Field(description='나라 이름', alias='CountryName')
    ] = None
    geo_id: Annotated[
        str | None,
        Field(description='엔티티 ID (검색에 쓴다)', alias='GeoId')
    ] = None
    geo_container_id: Annotated[
        str | None,
        Field(description='속한 도시의 엔티티 ID (도시는 자기 GeoId)', alias='GeoContainerId')
    ] = None
    tags: Annotated[
        list[str] | None,
        Field(description='후보 종류 표시 (GENERAL_SEARCH_V2 는 근처 공항 항목)', alias='Tags')
    ] = None
    airport_information: Annotated[
        'SkyscannerAutosuggestPlaceModel | None',
        Field(description='근처 공항 항목의 실제 후보 (공항)', alias='AirportInformation')
    ] = None
    distance: Annotated[
        SkyscannerDistanceModel | None,
        Field(description='검색한 장소에서 근처 공항까지의 거리', alias='Distance')
    ] = None


class SkyscannerAutosuggestSearchSearchFlightV1ResponseModel(RootModel[list[SkyscannerAutosuggestPlaceModel]]):
    """자동완성 응답 (최상위가 배열)."""
