"""국제선 판매처별 운임 조건 요청 쿼리·본문 (`flight`)."""

from pydantic import (
    Field,
)

from baenggipyo.core.schema import RequestModel

from typing import (
    Annotated,
)


# getPriceTransparency 에서 쓰는 필드만 남겼다. 웹의 상세규정 표(detail[].policy)는 내지 않으므로 받지 않고, detail 은 비었는지만 본다
# (웹도 detail 이 비면 tag 를 그리지 않는다). 무료 기한(cancelFeePeriod·changeFeePeriod)은 응답에 값이 있는 것을 본 적이 없어 형식을 몰라 받지 않는다
PRICE_TRANSPARENCY_QUERY: str = """
query getPriceTransparency($otaId: String!, $priceTransparencyUrl: String!, $priceTransparencyUrlSig: String) {
  priceTransparency(otaId: $otaId, priceTransparencyUrl: $priceTransparencyUrl, priceTransparencyUrlSig: $priceTransparencyUrlSig) {
    detail {
      id
    }
    tag {
      cabin {
        available
        identified
        quantity
        weight
      }
      cancel {
        available
        identified
        isFeeNeeded
      }
      change {
        available
        identified
        isFeeNeeded
      }
      checked {
        available
        identified
        quantity
        weight
      }
      isMileageAvailable
      isSeatSelectionAvailable
    }
  }
}
"""


class NaverPriceTransparencyRequestPayloadModel(RequestModel):
    """GraphQL `getPriceTransparency`(priceTransparency) 변수. 판매처 하나의 운임 조건을 묻는다."""

    ota_id: Annotated[
        str,
        Field(description='판매처 코드 (검색 운임의 partnerCode)', alias='otaId')
    ]
    price_transparency_url: Annotated[
        str,
        Field(description='검색 운임의 priceTransparencyUrl. 캐시 조회(selectedItineraries)에서만 채워지고 비어 있으면 묻지 않는다', alias='priceTransparencyUrl')
    ]
    price_transparency_url_sig: Annotated[
        str | None,
        Field(description='검색 운임의 priceTransparencyUrlSig', alias='priceTransparencyUrlSig')
    ] = None
