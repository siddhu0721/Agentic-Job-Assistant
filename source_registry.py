from job_sources.base import JobSource
from job_sources.greenhouse import GreenhouseSource
from job_sources.lever import LeverSource


def get_job_sources() -> list[JobSource]:

    return [
        GreenhouseSource(
            board_token="razorpaysoftwareprivatelimited",
            company="Razorpay"
        ),
        GreenhouseSource(
            board_token="Enterpret",
            company="Enterpret"
        ),
        GreenhouseSource(
            board_token="britive",
            company="Britive"
        ),
        GreenhouseSource(
            board_token="nexla",
            company="Nexla"
        ),
        LeverSource(
            site="hevodata",
            company="Hevo Data"
        ),

        LeverSource(
            site="acceldata",
            company="Acceldata"
        ),

        LeverSource(
            site="neuron7",
            company="Neuron7"
        )
    ]